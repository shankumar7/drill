"""Pose estimators behind one interface, plus an on-disk cache for recordings.

* ``YoloPoseEstimator``: Ultralytics YOLO11-pose, COCO 17 keypoints. Works
  everywhere; downloads its weights from GitHub on first use.
* ``RtmPoseEstimator``: RTMPose "body with feet" via ``rtmlib`` (ONNX Runtime),
  Halpe 26 keypoints incl. heels and toes. Downloads its models from
  download.openmmlab.com on first use.

``create_estimator("auto")`` prefers RTMPose when it can be loaded and falls
back to YOLO, so rules that need heels and toes run wherever possible.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from concurrent.futures import Executor, Future
from pathlib import Path
from typing import Protocol

import numpy as np

from backend.pose.skeleton import Pose

LOGGER = logging.getLogger(__name__)


def best_device() -> str:
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except ImportError:  # pragma: no cover
        pass
    return "cpu"


def _preload_onnxruntime_cuda() -> None:
    """Make onnxruntime-gpu use PyTorch's CUDA and cuDNN DLLs.

    The CUDA 12 build of onnxruntime-gpu is installed so it matches PyTorch (cu128).
    Importing torch first loads torch/lib's CUDA 12 + cuDNN 9 DLLs, which ONNX
    Runtime then reuses. Loading a second, different cuDNN (e.g. from nvidia-*
    pip packages via onnxruntime.preload_dlls) mixes two versions with the same
    DLL names and crashes with "Entry Point Not Found", so that is not done here."""
    try:
        import torch  # noqa: F401  (loads CUDA/cuDNN DLLs for ONNX Runtime)
    except Exception as exc:  # pragma: no cover - without torch RTMPose runs on the CPU
        LOGGER.warning("PyTorch unavailable (%s); RTMPose may run on the CPU", exc)


class PoseEstimator(Protocol):
    name: str
    schema: str

    def __call__(self, image: np.ndarray) -> list[Pose]: ...


class YoloPoseEstimator:
    schema = "coco17"

    def __init__(self, weights: str = "yolo11m-pose.pt", device: str | None = None, conf: float = 0.35, imgsz: int = 960):
        from ultralytics import YOLO

        self.device = device or best_device()
        self.weights = weights
        self.model = YOLO(weights)  # loads (and if needed downloads) the weights once, up front
        self._local = threading.local()
        self._local.model = self.model
        self.conf = conf
        self.imgsz = imgsz
        self.name = f"yolo:{Path(weights).stem}"

    def _thread_model(self):
        # Ultralytics models are not thread-safe, so each camera thread gets its own copy.
        model = getattr(self._local, "model", None)
        if model is None:
            from ultralytics import YOLO

            model = self._local.model = YOLO(self.weights)
        return model

    def __call__(self, image: np.ndarray) -> list[Pose]:
        result = self._thread_model().predict(
            image, conf=self.conf, imgsz=self.imgsz, device=self.device, verbose=False
        )[0]
        if result.keypoints is None or result.boxes is None:
            return []
        kps = result.keypoints.data.cpu().numpy()
        boxes = result.boxes.data.cpu().numpy()
        return [Pose(kps[i], "coco17", boxes[i, :4], float(boxes[i, 4])) for i in range(len(kps))]


class _Serialised:
    """One ``run`` at a time: a TensorRT engine aborts the process when two camera threads
    execute it together."""

    def __init__(self, session) -> None:
        self._session = session
        self._lock = threading.Lock()

    def run(self, *args, **kwargs):
        with self._lock:
            return self._session.run(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._session, name)


class RtmPoseEstimator:
    schema = "halpe26"

    def __init__(self, mode: str = "balanced", device: str | None = None, tensorrt: bool = False, trt_cache: str | Path | None = None):
        from rtmlib import BodyWithFeet

        device = device or best_device()
        backend = "onnxruntime"
        if device == "cuda":
            _preload_onnxruntime_cuda()
        self.model = BodyWithFeet(mode=mode, backend=backend, device=device)
        self.name = f"rtmpose-halpe26:{mode}"
        self.tensorrt = False
        if tensorrt and device == "cuda":
            self.tensorrt = self._enable_tensorrt(trt_cache)

    def _enable_tensorrt(self, cache: str | Path | None) -> bool:
        """Run both networks through TensorRT (FP16, engines cached on disk). Any failure
        leaves the normal CUDA sessions in place."""
        try:
            import os

            import onnxruntime as ort
            import tensorrt_libs

            os.add_dll_directory(os.path.dirname(tensorrt_libs.__file__))
            if "TensorrtExecutionProvider" not in ort.get_available_providers():
                return False
            cache_dir = Path(cache) if cache else Path("trt_cache")
            cache_dir.mkdir(parents=True, exist_ok=True)
            options = {
                "trt_fp16_enable": True, "trt_engine_cache_enable": True, "trt_engine_cache_path": str(cache_dir),
                "trt_timing_cache_enable": True,
                # the detector's NMS/TopK part is not supported by TensorRT: leave it to CUDA
                "trt_op_types_to_exclude": "TopK,NonMaxSuppression,NonZero,Loop,If",
            }  # fmt: skip
            quiet = ort.SessionOptions()
            quiet.log_severity_level = 3  # TensorRT prints shape warnings on every detector run
            sessions = {}
            for name, net in (("det", self.model.det_model), ("pose", self.model.pose_model)):
                path = getattr(net, "onnx_model", None) or net.session._model_path
                sessions[name] = ort.InferenceSession(path, quiet, providers=[("TensorrtExecutionProvider", options), "CUDAExecutionProvider"])
            self.model.det_model.session = _Serialised(sessions["det"])
            self.model.pose_model.session = _Serialised(sessions["pose"])
            return True
        except Exception as exc:  # noqa: BLE001 - TensorRT is an optional speed-up
            LOGGER.warning("TensorRT unavailable (%s); using CUDA", exc)
            return False

    def __call__(self, image: np.ndarray) -> list[Pose]:
        keypoints, scores = self.model(image)
        return self._poses(keypoints, scores)

    @staticmethod
    def _poses(keypoints, scores) -> list[Pose]:
        poses = []
        for kp, sc in zip(keypoints, scores):
            pts = np.column_stack([kp, sc])
            visible = pts[pts[:, 2] > 0.3, :2]
            bbox = np.concatenate([visible.min(0), visible.max(0)]) if len(visible) else np.zeros(4)
            poses.append(Pose(pts, "halpe26", bbox, float(np.mean(sc))))
        return poses

    def new_tracker(self, detect_every: int = 4, background: Executor | None = None, phase: int = 0) -> "BoxTracker":
        return BoxTracker(self, detect_every, background, phase)


class BoxTracker:
    """Live pose for ONE camera that runs the (slow) person detector only every few frames.

    In between, each person's box is predicted from the previous frame's skeleton, so only the
    pose network runs. A detection is forced when nobody is tracked or the tracked skeleton
    turns unreliable (e.g. the person left or moved fast), and a new person appears within
    ``detect_every`` frames.

    With ``background`` (an executor) the periodic detection runs beside the pose network, so no
    frame waits for it; its boxes are used by the first frame processed after it finishes.
    ``phase`` offsets cameras from each other so their detections do not coincide.
    """

    MARGIN = 1.25  # box = skeleton extent grown by this factor
    MIN_SCORE = 0.35

    def __init__(self, estimator: RtmPoseEstimator, detect_every: int = 4, background: Executor | None = None, phase: int = 0) -> None:
        self.est = estimator
        self.every = max(1, detect_every)
        self.boxes: np.ndarray | None = None
        self.count = phase
        self.background = background
        self.pending: Future | None = None
        self.last_detected = False

    def __call__(self, image: np.ndarray) -> list[Pose]:
        model = self.est.model
        lost = self.boxes is None or len(self.boxes) == 0
        due = self.count % self.every == 0
        self.count += 1
        if lost or (due and self.background is None):
            boxes, self.pending = model.det_model(image), None  # nobody tracked: wait for the detector
            self.last_detected = True
        else:
            boxes, self.last_detected = self.boxes, False
            if self.pending is not None and self.pending.done():
                boxes, self.pending = self._merge(self.pending.result(), self.boxes), None
                self.last_detected = True
            if due and self.pending is None:
                self.pending = self.background.submit(model.det_model, image)
        if boxes is None or len(boxes) == 0:
            self.boxes = None
            return []
        keypoints, scores = model.pose_model(image, bboxes=boxes)
        poses = self.est._poses(keypoints, scores)
        h, w = image.shape[:2]
        nxt = []
        for pose in poses:
            if pose.score < self.MIN_SCORE or not pose.bbox.any():
                continue  # unreliable: let the next frame detect again
            x0, y0, x1, y1 = pose.bbox
            cx, cy, bw, bh = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * self.MARGIN, (y1 - y0) * self.MARGIN
            nxt.append([max(0, cx - bw / 2), max(0, cy - bh / 2), min(w - 1, cx + bw / 2), min(h - 1, cy + bh / 2)])
        self.boxes = np.array(nxt, dtype=np.float32) if len(nxt) == len(poses) else None
        return poses

    @staticmethod
    def _merge(detected, tracked: np.ndarray):
        """A background detection is a frame or two old: where it sees someone already tracked,
        keep the fresher tracked box; take its boxes for newcomers; drop what it no longer sees."""
        out = []
        for box in [] if detected is None else detected:
            best = max(tracked, key=lambda t: _iou(box, t))
            out.append(best if _iou(box, best) > 0.3 else box[:4])
        return np.array(out, dtype=np.float32)


def _iou(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def create_estimator(kind: str = "auto", **kwargs) -> PoseEstimator:
    """``kind``: "auto", "rtmpose" or "yolo"."""
    if kind in ("auto", "rtmpose"):
        try:
            return RtmPoseEstimator(**{k: v for k, v in kwargs.items() if k in ("mode", "device", "tensorrt", "trt_cache")})
        except Exception as exc:  # model download blocked, rtmlib missing, ...
            if kind == "rtmpose":
                raise
            LOGGER.warning("RTMPose unavailable (%s); falling back to YOLO11-pose without heel/toe points", exc)
    return YoloPoseEstimator(**{k: v for k, v in kwargs.items() if k in ("weights", "device", "conf", "imgsz")})


class PoseCache:
    """Pose results for a recorded video, computed once and stored as JSON.

    Keyed by the video's size, modification time, first, middle and last MB, and the estimator
    name, so a changed file or a different model does not return stale results. A damaged cache
    file counts as "not cached".
    """

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _key(self, video: Path, estimator_name: str) -> Path:
        h = hashlib.sha1()
        stat = video.stat()
        h.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
        with video.open("rb") as fh:
            for offset in (0, max(0, stat.st_size // 2 - (1 << 19)), max(0, stat.st_size - (1 << 20))):
                fh.seek(offset)
                h.update(fh.read(1 << 20))
        h.update(estimator_name.encode())
        return self.directory / f"{video.stem}-{h.hexdigest()[:16]}.json"

    def load(self, video: str | Path, estimator_name: str) -> dict[int, list[Pose]] | None:
        path = self._key(Path(video), estimator_name)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            return {
                int(i): [Pose(np.array(p["k"]), data["schema"], np.array(p["b"]), p["s"]) for p in poses]
                for i, poses in data["frames"].items()
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            LOGGER.warning("Pose cache %s is unreadable; analysing the video again", path.name)
            return None

    def save(self, video: str | Path, estimator_name: str, schema: str, frames: dict[int, list[Pose]]) -> None:
        path = self._key(Path(video), estimator_name)
        data = {
            "schema": schema,
            "frames": {
                str(i): [{"k": np.round(p.keypoints, 2).tolist(), "b": np.round(p.bbox, 1).tolist(), "s": round(p.score, 3)} for p in poses]
                for i, poses in frames.items()
            },
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(path)  # an interrupted write never leaves half a cache file


def poses_for_video(video: str | Path, estimator: PoseEstimator, cache: PoseCache | None = None, progress=None) -> dict[int, list[Pose]]:
    """Run (or load cached) pose estimation on every frame of a video."""
    import cv2

    if cache is not None:
        cached = cache.load(video, estimator.name)
        if cached is not None:
            return cached
    cap = cv2.VideoCapture(str(video))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frames: dict[int, list[Pose]] = {}
    index = 0
    while True:
        ok, image = cap.read()
        if not ok:
            break
        frames[index] = estimator(image)
        index += 1
        if progress is not None:
            progress(index, total)
    cap.release()
    if cache is not None:
        cache.save(video, estimator.name, estimator.schema, frames)
    return frames
