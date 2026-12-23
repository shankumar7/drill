"""Background work: running the live cameras and asking the AI coach.

Heavy work runs on QThreads so the window never freezes. The pose model is
loaded once and shared.
"""

from __future__ import annotations

from backend.i18n import t as tr
import logging
import threading
import time
import traceback
from collections import deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, wait
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from backend.drill.evaluator import Observation, judge_window
from backend.drill.rules import ONCE
from backend.drill.take import follow_subject
from backend.media.sources import LiveCameraSource
from backend.pose.estimators import create_estimator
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
            coaching.note = tr('AI coach failed ({0}); showing drill cues.', exc)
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
        except Exception as exc:  # the first evaluation will retry and show the error
            traceback.print_exc()
            self.failed.emit(f"{type(exc).__name__}: {exc}")


_last_status = {}


def now_status_due(worker) -> bool:
    """At most one status line a second."""
    t = time.monotonic()
    if t - _last_status.get(id(worker), 0) > 1.0:
        _last_status[id(worker)] = t
        return True
    return False


def recent_history(history, now, window, offline):
    """Camera futures can arrive in any order. Drop a view once the person is gone."""
    newest = {}
    for o in history:
        newest[o.view] = max(newest.get(o.view, o.t), o.t)
    return deque(o for o in history if o.t >= now-window and o.view not in offline
                 and newest[o.view] >= now-1.0)


def judge_with_advice(observations, position, height, pace):
    result = judge_window(observations, position, height, pace)
    try:
        from backend.ml.registry import advise
        return result, advise(observations, position, result)
    except Exception:
        logging.exception("Optional local model unavailable")
        return result, []


class LiveWorker(QThread):
    """Read live cameras, estimate pose, and re-evaluate the last few seconds."""

    advice = Signal(object)
    frames = Signal(object)  # {view: (image, pose | None)}
    result = Signal(object)  # PositionResult | None
    status = Signal(str)
    failed = Signal(str)

    WINDOW_S = 6.0
    ONCE_WINDOW_S = 20.0  # a turn or halt must stay in view from the stance before it to the one after
    ONCE_KEEP_S = 2.5  # and may have begun by the time the instructor's word is recognised
    EVAL_EVERY_S = 0.5

    def __init__(self, cameras: dict[str, str], position, height_cm: float, settings: Settings, portraits: list | None = None, use_measured_height: bool = False, phone=None) -> None:
        super().__init__()
        self.phone = phone  # backend.phone.PhoneHub, for a view whose device is "phone"
        self.portraits = portraits or []  # the cadet's registered photos (BGR): his face is the target
        self.lock = None
        self.use_measured_height = use_measured_height  # no cadet chosen: judge with the measured height
        self._relock = threading.Event()
        self._restart_scoring = threading.Event()
        self._generation = 0  # bumped whenever earlier results stop applying
        self._wake = threading.Event()  # a new camera frame or a finished pose
        self._ui_busy_since = 0.0  # when the window was last given frames it has not drawn yet
        self.cameras = {view: dev for view, dev in cameras.items() if dev.strip()}
        self.position = position
        self._keep_s = 0.0
        self.height_cm = height_cm
        self.settings = settings
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def shown(self) -> None:
        """The window has drawn the last frames and can take newer ones."""
        self._ui_busy_since = 0.0
        self._wake.set()

    def set_position(self, position) -> None:
        """Judge another drill from now on. Cameras and the cadet lock carry on."""
        self.position = position
        self._keep_s = self.ONCE_KEEP_S if position in ONCE else 0.0
        self._generation += 1
        self._restart_scoring.set()
        self._wake.set()

    def relock(self) -> None:
        """Forget the target: the next person in front of the cameras becomes the cadet."""
        self._relock.set()
        self._keep_s = 0.0
        self._generation += 1
        self._restart_scoring.set()  # what was seen of the previous cadet must not be scored

    def _load_floors(self):
        """Each camera's floor calibration, and what is wrong with any that cannot be fully trusted."""
        from backend.calibration.ground_plane import GroundPlaneMapper

        floors, problems = {}, {}
        for view, dev in self.cameras.items():
            if dev == "phone":
                continue  # a calibration belongs to the PC camera of that role, not to a phone
            mapper = GroundPlaneMapper.load(data_dir() / "calibration" / f"{view}.yaml")
            if not mapper.is_ready:
                continue
            settings = self.settings.camera_kwargs(view)
            problem = mapper.problem(settings["rotation"], settings["mirror"])
            if problem:
                problems[view] = problem
            if problem and mapper.width is not None:
                continue  # certainly wrong; an old file may still be right, so it is kept and flagged
            floors[view] = mapper
        return floors, problems

    def _make_lock(self):
        from backend.identity import TargetLock
        from backend.identity.face import FaceEngine

        faces = FaceEngine(data_dir() / "models" / "insightface" / "buffalo_l", self.settings.device)
        if faces.available:
            faces.load()  # once, here: the camera threads must not race to load it
        floors, _ = self._load_floors()
        view = "front" if "front" in self.cameras else next(iter(self.cameras))
        lock = TargetLock(faces, floors, signal_view=view if self.settings.gesture_lock else None)
        for photo in self.portraits:
            if lock.enrol_from_photo(photo):
                break
        return lock

    def run(self) -> None:
        sources: dict[str, LiveCameraSource] = {}
        pool = ThreadPoolExecutor(max_workers=max(len(self.cameras), 1), thread_name_prefix="live-pose")
        judge = ProcessPoolExecutor(max_workers=1)  # the rules run on another core, never stalling the cameras
        detector = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-detect")
        pending = None
        try:
            if not self.cameras:
                raise RuntimeError(tr('No cameras assigned. Choose them on the Cameras page.'))
            self.status.emit(tr('Loading pose model…'))
            estimator = get_estimator(self.settings)
            start = time.monotonic()
            for view, dev in self.cameras.items():
                if dev == "phone" and self.phone is not None:
                    sources[view] = self.phone.source(view, start, on_frame=self._wake.set)
                    continue
                device = int(dev) if dev.strip().isdigit() else dev.strip()
                sources[view] = LiveCameraSource(device, view, clock_start=start, on_frame=self._wake.set, **self.settings.camera_kwargs(view))
            self.status.emit(tr('Live: {0}', ', '.join(sources)))
            lock = self.lock = self._make_lock() if self.settings.lock_target else None
            from backend.calibration.height import HeightEstimator

            floors, problems = self._load_floors()
            ruler = HeightEstimator(floors, self.settings.camera_hfov)
            history: deque[Observation] = deque()
            start_height = self.height_cm
            last_eval = 0.0
            judged_once = None  # the generation whose turn or halt has been judged
            last_box: dict[str, tuple[float, object]] = {}  # view -> (time seen, bbox)
            smoothers = {view: PoseSmoother() for view in sources}  # steady live skeleton
            # run the person detector only every few frames per camera (RTMPose only)
            make = getattr(estimator, "new_tracker", None)
            every = self.settings.live_detect_every
            runners = {
                view: make(every, detector, phase=i * every // len(sources)) if make else estimator
                for i, view in enumerate(sources)
            }

            def work(view, frame):
                found = runners[view](frame.image)
                if lock is None:
                    return found, None
                return found, lock.select(view, frame.image, found, frame.timestamp)

            faults: dict[str, float] = {}

            def fault(what: str, view: str = "") -> None:
                """One bad frame or a dead scoring process must not end the session: log it (at
                most every 10 s per source) and carry on."""
                key = f"{what}:{view}"
                if time.monotonic() - faults.get(key, -99.0) > 10.0:
                    faults[key] = time.monotonic()
                    logging.getLogger(__name__).exception("Live mode: %s failed (%s); carrying on", what, view or "all")

            breaks: dict[str, int] = {}  # view -> how often its picture of the cadet was interrupted
            running: dict[str, tuple] = {}  # view -> (frame, future): each camera goes at its own pace
            outbox: dict[str, tuple] = {}  # newest result per camera, waiting for the window
            seen_sizes: dict[str, tuple] = {}  # view -> (picture shape, calibration)
            while not self._stop.is_set():
                self._wake.wait(0.05)
                self._wake.clear()
                if self._relock.is_set() and lock is not None:
                    self._relock.clear()
                    wait([future for _, future in running.values()])
                    running.clear()
                    lock.reset()
                    ruler.reset()
                    self.height_cm = start_height
                    last_box.clear()

                if self._restart_scoring.is_set():
                    self._restart_scoring.clear()
                    keep_from = time.monotonic() - start - self._keep_s
                    history = deque(o for o in history if self._keep_s and o.t >= keep_from)
                    judged_once = None
                    # An answer still being worked out is stale (its generation is old). Wait for it if
                    # it has started: several at once would only queue up in the one scoring process.
                    if pending is not None and pending.cancel():
                        pending = None
                    last_eval = 0.0

                done = [view for view, (_, future) in running.items() if future.done()]
                for view in done:
                    frame, future = running.pop(view)
                    try:
                        found, chosen = future.result()
                    except Exception:  # noqa: BLE001 - this frame counts as "nobody seen"
                        fault("pose", view)
                        found, chosen = [], None
                        runners[view] = make(every, detector) if make else runners[view]  # fresh box tracking
                    if view in floors:
                        seen_sizes[view] = (frame.image.shape, floors[view])
                    seen = last_box.get(view)
                    # follow the same cadet; re-pick only after 1 s out of view
                    previous = seen[1] if seen and frame.timestamp - seen[0] < 1.0 else None
                    subject = chosen if lock is not None else follow_subject(found, previous)
                    if subject is not None:
                        last_box[view] = (frame.timestamp, subject.bbox)
                        history.append(Observation(frame.timestamp, view, subject))  # raw pose for measuring
                        ruler.add(view, subject, frame.image.shape)
                        subject = smoothers[view](subject, frame.timestamp)  # smoothed pose for drawing
                    outbox[view] = (frame.image, subject)
                for view, src in sources.items():  # hand each free camera its newest frame
                    if view not in running and (frame := src.latest()) is not None:
                        future = pool.submit(work, view, frame)
                        running[view] = (frame, future)
                        future.add_done_callback(lambda _: self._wake.set())
                # never queue frames behind a busy window: that would show the past
                if outbox and time.monotonic() - self._ui_busy_since > 0.25:
                    self._ui_busy_since = time.monotonic()
                    self.frames.emit(outbox)
                    outbox = {}
                if now_status_due(self):
                    offline = [view for view, src in sources.items() if not src.online]
                    text = tr('Live: {0}', ', '.join(sources))
                    if lock is not None:
                        text += f" · {tr(lock.status())}"
                    if offline:
                        text += tr(' · CAMERA OFFLINE: ') + ", ".join(offline)
                    for view, (frame_shape, mapper) in seen_sizes.items():
                        if not mapper.matches_geometry(frame_shape):
                            problems[view] = tr('picture size differs from calibration, calibrate again')
                    for view, problem in problems.items():
                        text += f" · {tr(view)} {tr(problem)}"
                    measured = ruler.height_cm()
                    if measured is not None:
                        text += tr(' · height {0:.0f} cm ({1} camera(s))', measured, len(ruler.per_camera()))
                        # a calibration flagged above may be wrong: show its height, but do not score with it
                        if self.use_measured_height and not problems.keys() & ruler.per_camera().keys():
                            self.height_cm = measured
                    self.status.emit(text)
                now = time.monotonic() - start
                offline = {view for view, src in sources.items() if not src.online}
                for view in offline:
                    breaks[view] = breaks.get(view, 0) + 1
                if lock is not None:
                    for view, since in lock.take_wrong().items():  # it had been following somebody else
                        history = deque(o for o in history if o.view != view or o.t < since)
                        breaks[view] = breaks.get(view, 0) + 1
                doubt = lock is not None and lock.in_doubt(now)  # is it still him? then judge nothing yet
                window = self.ONCE_WINDOW_S if self.position in ONCE else self.WINDOW_S
                if history:
                    views = {o.view for o in history}
                    history = recent_history(history, now, window, offline)
                    for view in views - {o.view for o in history}:
                        breaks[view] = breaks.get(view, 0) + 1
                    if not history:
                        self.advice.emit([])
                        self.result.emit(None)
                if pending is not None and pending.done() and not doubt:
                    try:
                        value, hints = pending.result()
                        if judged == self._generation and history and all(breaks.get(v, 0) == n for v, n in judged_views.items()):  # not asked for under an earlier drill or cadet
                            self.advice.emit(hints)
                            self.result.emit(value)
                            if value is not None and self.position in ONCE:
                                judged_once = judged  # keep this judgement until asked again
                    except Exception:  # noqa: BLE001 - e.g. the scoring process died
                        fault("scoring")
                    finally:
                        pending = None
                if pending is None and not doubt and judged_once != self._generation and now - last_eval >= self.EVAL_EVERY_S and history:
                    last_eval = now
                    judged = self._generation
                    judged_views = {o.view: breaks.get(o.view, 0) for o in history}
                    args = (list(history), self.position, self.height_cm, self.settings.paces_per_min)
                    try:
                        pending = judge.submit(judge_with_advice, *args)
                    except Exception:  # noqa: BLE001 - the scoring process died: start another
                        fault("scoring")
                        judge.shutdown(wait=False, cancel_futures=True)
                        judge = ProcessPoolExecutor(max_workers=1)
        except Exception as exc:
            traceback.print_exc()
            logging.getLogger(__name__).exception("Live mode stopped with an error")
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            pool.shutdown(wait=True)
            detector.shutdown(wait=True)
            judge.shutdown(wait=True, cancel_futures=True)
            # release all cameras at once: DirectShow takes about a second per camera
            closers = [threading.Thread(target=src.close, daemon=True) for src in sources.values()]
            for c in closers:
                c.start()
            for c in closers:
                c.join(5.0)
