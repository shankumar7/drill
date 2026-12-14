"""Face detection (SCRFD) and recognition (ArcFace) with the InsightFace "buffalo_l" ONNX models.

Run directly through onnxruntime, so the insightface package itself is not needed."""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

LOGGER = logging.getLogger(__name__)

# narrower faces (pixels in the camera frame) give unreliable embeddings: measured on the drill
# footage, different people scored up to 0.65 below this size and 0.49 above it
MIN_FACE_PX = 20
ARCFACE_TEMPLATE = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32
)  # fmt: skip
STRIDES = (8, 16, 32)


def _nms(boxes: np.ndarray, scores: np.ndarray, thr: float = 0.4) -> list[int]:
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(boxes[i, 0], boxes[order[1:], 0])
        yy1 = np.maximum(boxes[i, 1], boxes[order[1:], 1])
        xx2 = np.minimum(boxes[i, 2], boxes[order[1:], 2])
        yy2 = np.minimum(boxes[i, 3], boxes[order[1:], 3])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        iou = inter / (area[i] + area[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= thr]
    return keep


class FaceEngine:
    def __init__(self, model_dir: Path, device: str = "auto") -> None:
        self.model_dir = Path(model_dir)
        self.device = device
        self.det = None
        self.rec = None

    def load(self) -> None:
        import onnxruntime as ort

        try:
            import torch  # noqa: F401  (loads the CUDA DLLs onnxruntime reuses)
        except Exception:  # noqa: BLE001
            pass
        use_gpu = self.device != "cpu" and "CUDAExecutionProvider" in ort.get_available_providers()
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if use_gpu else ["CPUExecutionProvider"]
        self.det = ort.InferenceSession(str(self.model_dir / "det_10g.onnx"), providers=providers)
        self.rec = ort.InferenceSession(str(self.model_dir / "w600k_r50.onnx"), providers=providers)
        LOGGER.info("Face models loaded (%s)", providers[0])

    @property
    def available(self) -> bool:
        return (self.model_dir / "det_10g.onnx").exists() and (self.model_dir / "w600k_r50.onnx").exists()

    def detect(self, image: np.ndarray, size: int = 160, thresh: float = 0.5) -> list[tuple[np.ndarray, np.ndarray, float]]:
        """Faces as (box x1y1x2y2, 5 landmarks (5,2), score) in the image's own pixels."""
        if self.det is None:
            self.load()
        h, w = image.shape[:2]
        scale = size / max(h, w)
        resized = cv2.resize(image, (max(1, int(w * scale)), max(1, int(h * scale))))
        canvas = np.zeros((size, size, 3), dtype=np.uint8)
        canvas[: resized.shape[0], : resized.shape[1]] = resized
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 128, (size, size), (127.5, 127.5, 127.5), swapRB=True)
        outs = self.det.run(None, {self.det.get_inputs()[0].name: blob})
        boxes_all, kps_all, scores_all = [], [], []
        for idx, stride in enumerate(STRIDES):
            scores = outs[idx].reshape(-1)
            bbox = outs[idx + 3].reshape(-1, 4) * stride
            kps = outs[idx + 6].reshape(-1, 10) * stride
            n = size // stride
            centres = np.stack(np.mgrid[:n, :n][::-1], axis=-1).astype(np.float32).reshape(-1, 2) * stride
            centres = np.repeat(centres, 2, axis=0)  # two anchors per cell
            keep = np.where(scores >= thresh)[0]
            if not len(keep):
                continue
            c = centres[keep]
            b = bbox[keep]
            boxes_all.append(np.stack([c[:, 0] - b[:, 0], c[:, 1] - b[:, 1], c[:, 0] + b[:, 2], c[:, 1] + b[:, 3]], axis=1))
            k = kps[keep]
            kps_all.append(np.stack([c[:, 0:1] + k[:, 0::2], c[:, 1:2] + k[:, 1::2]], axis=-1).reshape(-1, 5, 2))
            scores_all.append(scores[keep])
        if not boxes_all:
            return []
        boxes, kps, scores = np.concatenate(boxes_all), np.concatenate(kps_all), np.concatenate(scores_all)
        return [(boxes[i] / scale, kps[i] / scale, float(scores[i])) for i in _nms(boxes, scores)]

    def embed(self, image: np.ndarray, landmarks: np.ndarray) -> np.ndarray:
        """Unit-length 512-d face embedding from an image and its 5 landmarks."""
        if self.rec is None:
            self.load()
        matrix, _ = cv2.estimateAffinePartial2D(landmarks.astype(np.float32), ARCFACE_TEMPLATE, method=cv2.LMEDS)
        if matrix is None:
            raise ValueError("face alignment failed")
        aligned = cv2.warpAffine(image, matrix, (112, 112), borderValue=0)
        blob = cv2.dnn.blobFromImage(aligned, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        vec = self.rec.run(None, {self.rec.get_inputs()[0].name: blob})[0].reshape(-1)
        return (vec / (np.linalg.norm(vec) + 1e-9)).astype(np.float32)

    def best_face(self, image: np.ndarray, min_px: float = MIN_FACE_PX) -> tuple[np.ndarray, float] | None:
        """Embedding of the largest confident face in ``image`` (a head crop or a portrait)."""
        faces = [f for f in self.detect(image) if f[0][2] - f[0][0] >= min_px]
        if not faces:
            return None
        box, kps, score = max(faces, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
        try:
            return self.embed(image, kps), score
        except ValueError:
            return None
