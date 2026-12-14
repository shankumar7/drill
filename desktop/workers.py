"""Background work: evaluating a recorded take and running live cameras.

Heavy work runs on QThreads so the window never freezes. The pose model is
loaded once and shared.
"""

from __future__ import annotations

import logging
import threading
import time
import traceback
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from backend.drill.evaluator import Observation, evaluate, main_result
from backend.drill.take import follow_subject, load_take
from backend.media.sources import LiveCameraSource
from backend.pose.estimators import PoseCache, create_estimator
from backend.pose.smoothing import PoseSmoother
from desktop.settings import Settings, data_dir

class CoachWorker(QThread):
    """Ask the local AI model to phrase the coaching (can take a few seconds)."""

    done = Signal(object, object)  # (result it belongs to, Coaching)

    def __init__(self, result, settings: Settings, quiet: bool = False) -> None:
        super().__init__()
        self.result_obj = result
        self.settings = settings
        self.quiet = quiet  # automatic request: say nothing if the AI coach is not set up

    def run(self) -> None:
        from backend.coach import LocalModel, ai_coaching, rule_coaching

        try:
            model = LocalModel(self.settings.coach_model, self.settings.coach_url, timeout_s=60.0)
            model.ensure_running()
            if self.quiet and not model.status()[0]:
                self.done.emit(self.result_obj, None)
                return
            coaching = ai_coaching(self.result_obj, model, self.settings.coach_language)
        except Exception as exc:  # noqa: BLE001 - never lose the coaching over the AI
            logging.getLogger("drilleval").exception("AI coach failed")
            coaching = rule_coaching(self.result_obj, self.settings.coach_language)
            coaching.note = f"AI coach failed ({exc}); showing drill cues."
        self.done.emit(self.result_obj, coaching)


_estimator = None
_estimator_key = None
_estimator_lock = threading.Lock()


def get_estimator(settings: Settings):
    """Load (once) the pose model chosen in settings."""
    global _estimator, _estimator_key
    key = (settings.pose_model, settings.yolo_weights, settings.device, settings.rtm_mode, settings.use_tensorrt)
    with _estimator_lock:
        if _estimator is None or _estimator_key != key:
            weights = Path(settings.yolo_weights)
            if not weights.is_absolute() and not weights.exists():
                weights = data_dir() / "models" / settings.yolo_weights
                weights.parent.mkdir(parents=True, exist_ok=True)
            kwargs = settings.estimator_kwargs()
            kwargs["weights"] = str(weights)
            _estimator = create_estimator(settings.pose_model, **kwargs)
            _estimator_key = key
    return _estimator


def _warm_coach(settings: Settings) -> None:
    from backend.coach import LocalModel

    try:
        model = LocalModel(settings.coach_model, settings.coach_url)
        if model.ensure_running() and model.status()[0]:
            model.warm()
    except Exception:  # noqa: BLE001 - the coach falls back to drill cues
        logging.getLogger("drilleval").info("AI coach warm-up skipped", exc_info=True)


class ModelWarmup(QThread):
    """Load the pose model and run it once on a blank frame when the app opens, so the
    first evaluation starts at once instead of pausing to load weights and CUDA kernels."""

    ready = Signal(str)  # model name
    failed = Signal(str)

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings

    def run(self) -> None:
        try:
            import numpy as np

            estimator = get_estimator(self.settings)
            estimator(np.zeros((480, 640, 3), dtype=np.uint8))
            self.ready.emit(estimator.name)
            if self.settings.coach_ai:  # load the AI coach too (plain thread: never blocks closing)
                threading.Thread(target=_warm_coach, args=(self.settings,), daemon=True).start()
        except Exception as exc:  # the first evaluation will retry and show the error
            traceback.print_exc()
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class TakeWorker(QThread):
    """Run pose on every view of a recorded take, then evaluate it."""

    progress = Signal(str, int)  # message, percent
    finished_ok = Signal(object, object, object)  # take, results, main result
    failed = Signal(str)

    def __init__(self, take_dir: Path, position, height_cm: float, settings: Settings) -> None:
        super().__init__()
        self.take_dir = take_dir
        self.position = position
        self.height_cm = height_cm
        self.settings = settings

    def run(self) -> None:
        try:
            self.progress.emit("Loading pose model…", 2)
            estimator = get_estimator(self.settings)
            views = [v for v in ("front", "side", "back") if (self.take_dir / f"{v}.mp4").exists()]
            done: dict[str, float] = {}

            def on_progress(view: str, i: int, n: int) -> None:
                done[view] = i / max(n, 1)
                if i % 10 == 0 or i == n:
                    pct = 5 + int(85 * sum(done.values()) / max(len(views), 1))
                    self.progress.emit(f"Estimating pose: {view} camera ({i}/{n} frames)", pct)

            self.progress.emit("Aligning camera views on audio…", 4)
            take = load_take(self.take_dir, estimator, PoseCache(data_dir() / "cache" / "pose"), progress=on_progress)
            self.progress.emit("Scoring held positions…", 95)
            results = evaluate(take.observations, self.position, self.height_cm, self.settings.paces_per_min)
            self.finished_ok.emit(take, results, main_result(results, self.position))
        except Exception as exc:  # report every failure to the user
            traceback.print_exc()
            self.failed.emit(f"{type(exc).__name__}: {exc}")


_last_status = {}


def now_status_due(worker) -> bool:
    t = time.monotonic()
    if t - _last_status.get(id(worker), 0) > 1.0:
        _last_status[id(worker)] = t
        return True
    return False


class LiveWorker(QThread):
    """Read live cameras, estimate pose, and re-evaluate the last few seconds."""

    frames = Signal(object)  # {view: (image, pose | None)}
    result = Signal(object)  # PositionResult | None
    status = Signal(str)
    failed = Signal(str)

    WINDOW_S = 6.0
    EVAL_EVERY_S = 0.5

    def __init__(self, cameras: dict[str, str], position, height_cm: float, settings: Settings, portraits: list | None = None, use_measured_height: bool = False) -> None:
        super().__init__()
        self.portraits = portraits or []  # the cadet's registered photos (BGR): his face is the target
        self.lock = None
        self.use_measured_height = use_measured_height  # no cadet chosen: judge with the measured height
        self._relock = threading.Event()
        self.cameras = {view: dev for view, dev in cameras.items() if dev.strip()}
        self.position = position
        self.height_cm = height_cm
        self.settings = settings
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def relock(self) -> None:
        """Forget the target: the next person in front of the cameras becomes the cadet."""
        self._relock.set()

    def _make_lock(self):
        from backend.identity import TargetLock
        from backend.identity.face import FaceEngine

        faces = FaceEngine(data_dir() / "models" / "insightface" / "buffalo_l", self.settings.device)
        if faces.available:
            faces.load()  # once, here: the camera threads must not race to load it
        from backend.calibration.ground_plane import GroundPlaneMapper

        floors = {v: GroundPlaneMapper.load(data_dir() / "calibration" / f"{v}.yaml") for v in self.cameras}
        lock = TargetLock(faces, floors)
        for photo in self.portraits:
            if lock.enrol_from_photo(photo):
                break
        return lock

    def run(self) -> None:
        sources: dict[str, LiveCameraSource] = {}
        pool = ThreadPoolExecutor(max_workers=max(len(self.cameras), 1), thread_name_prefix="live-pose")
        judge = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-judge")  # rules run beside the camera loop
        pending = None
        try:
            if not self.cameras:
                raise RuntimeError("No cameras assigned. Choose them on the Cameras page.")
            self.status.emit("Loading pose model…")
            estimator = get_estimator(self.settings)
            start = time.monotonic()
            for view, dev in self.cameras.items():
                device = int(dev) if dev.strip().isdigit() else dev.strip()
                sources[view] = LiveCameraSource(device, view, clock_start=start, **self.settings.camera_kwargs(view))
            self.status.emit(f"Live: {', '.join(sources)}")
            lock = self.lock = self._make_lock() if self.settings.lock_target else None
            from backend.calibration.ground_plane import GroundPlaneMapper
            from backend.calibration.height import HeightEstimator

            ruler = HeightEstimator(
                {v: GroundPlaneMapper.load(data_dir() / "calibration" / f"{v}.yaml") for v in sources}, self.settings.camera_hfov
            )
            history: deque[Observation] = deque()
            last_eval = 0.0
            last_box: dict[str, tuple[float, object]] = {}  # view -> (time seen, bbox)
            smoothers = {view: PoseSmoother() for view in sources}  # steady live skeleton
            # run the person detector only every few frames per camera (RTMPose only)
            make = getattr(estimator, "new_tracker", None)
            runners = {view: (make(self.settings.live_detect_every) if make else estimator) for view in sources}
            while not self._stop.is_set():
                shown = {}
                latest = {view: src.latest() for view, src in sources.items()}
                latest = {view: frame for view, frame in latest.items() if frame is not None}
                # estimate every camera's newest frame at the same time
                if self._relock.is_set() and lock is not None:
                    self._relock.clear()
                    lock.reset()
                    ruler.reset()
                    last_box.clear()

                def work(kv):
                    view, frame = kv
                    found = runners[view](frame.image)
                    if lock is None:
                        return found, None
                    return found, lock.select(view, frame.image, found, frame.timestamp)

                poses = dict(zip(latest, pool.map(work, latest.items())))
                for view, frame in latest.items():
                    seen = last_box.get(view)
                    # follow the same cadet; re-pick only after 1 s out of view
                    previous = seen[1] if seen and frame.timestamp - seen[0] < 1.0 else None
                    found, chosen = poses[view]
                    subject = chosen if lock is not None else follow_subject(found, previous)
                    if subject is not None:
                        last_box[view] = (frame.timestamp, subject.bbox)
                        history.append(Observation(frame.timestamp, view, subject))  # raw pose for measuring
                        ruler.add(view, subject, frame.image.shape)
                        subject = smoothers[view](subject, frame.timestamp)  # smoothed pose for drawing
                    shown[view] = (frame.image, subject)
                if shown:
                    self.frames.emit(shown)
                if lock is not None and now_status_due(self):
                    text = f"Live: {', '.join(sources)} · {lock.status()}"
                    measured = ruler.height_cm()
                    if measured is not None:
                        text += f" · height {measured:.0f} cm ({len(ruler.per_camera())} camera(s))"
                        if self.use_measured_height:
                            self.height_cm = measured
                    self.status.emit(text)
                now = time.monotonic() - start
                while history and history[0].t < now - self.WINDOW_S:
                    history.popleft()
                if pending is not None and pending.done():
                    try:
                        self.result.emit(pending.result())
                    finally:
                        pending = None
                if pending is None and now - last_eval >= self.EVAL_EVERY_S and history:
                    last_eval = now
                    window = list(history)
                    pending = judge.submit(lambda w=window: main_result(
                        evaluate(w, self.position, self.height_cm, self.settings.paces_per_min), self.position))
                if not shown:
                    time.sleep(0.01)
        except Exception as exc:
            traceback.print_exc()
            logging.getLogger(__name__).exception("Live mode stopped with an error")
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            pool.shutdown(wait=True)
            judge.shutdown(wait=True)
            # release all cameras at once: DirectShow takes about a second per camera
            closers = [threading.Thread(target=src.close, daemon=True) for src in sources.values()]
            for c in closers:
                c.start()
            for c in closers:
                c.join(5.0)
