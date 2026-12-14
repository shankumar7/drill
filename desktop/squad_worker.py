"""Background worker for squad mode (live cameras or a recorded folder)."""

from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from backend.media.audio_sync import align_views
from backend.media.cameras import parse_device
from backend.media.sources import LiveCameraSource, VideoFileSource
from backend.identity.face import FaceEngine
from backend.identity.squad import SquadMemory
from backend.squad.engine import SquadEngine
from desktop.settings import Settings, data_dir
from desktop.workers import get_estimator

STEP_HZ = 10.0


class SquadWorker(QThread):
    frames = Signal(object)  # {camera: (image, [(pose, label, status)])}
    table = Signal(object)  # list of row dicts
    status = Signal(str)
    failed = Signal(str)

    def __init__(self, calibration_dir: Path, settings: Settings, position, recorded: Path | None = None) -> None:
        super().__init__()
        self.calibration_dir = calibration_dir
        self.settings = settings
        self.position = position
        self.recorded = recorded
        self._stop = threading.Event()
        self._roll_call: tuple[dict, int, dict] | None = None
        self.engine: SquadEngine | None = None

    def stop(self) -> None:
        self._stop.set()

    def request_roll_call(self, names_by_slot: dict[str, str], ranks: int, heights: dict[str, float]) -> None:
        self._roll_call = (names_by_slot, ranks, heights)

    def _open_sources(self, cameras: list[str]):
        if self.recorded is not None:
            videos = {c: self.recorded / f"{c}.mp4" for c in cameras if (self.recorded / f"{c}.mp4").exists()}
            if not videos:
                raise FileNotFoundError(f"No videos named after calibrated cameras ({', '.join(cameras)}) in {self.recorded}")
            offsets = {v: r.offset for v, r in align_views(videos).items()} if len(videos) > 1 else {}
            return {c: VideoFileSource(p, c, offsets.get(c, 0.0)) for c, p in videos.items()}
        sources, start = {}, time.monotonic()
        for c in cameras:
            dev = self.settings.cameras.get(c, "").strip()
            if dev:
                sources[c] = LiveCameraSource(parse_device(dev), c, clock_start=start, **self.settings.camera_kwargs(c))
        if not sources:
            raise RuntimeError("None of the calibrated cameras has a camera assigned on the Cameras page (calibration names must match the roles: front, side, back, corner).")
        return sources

    def run(self) -> None:
        sources = {}
        try:
            self.engine = SquadEngine.from_folder(self.calibration_dir)
            faces = FaceEngine(data_dir() / "models" / "insightface" / "buffalo_l", self.settings.device)
            if faces.available:
                faces.load()
            self.engine.memory = SquadMemory(faces)
            cameras = list(self.engine.camera_ids)
            self.status.emit("Loading pose model…")
            estimator = get_estimator(self.settings)
            sources = self._open_sources(cameras)
            self.status.emit(f"Squad mode: {', '.join(sources)}")
            recorded = self.recorded is not None
            t, end = (min(s.start for s in sources.values()), max(s.end for s in sources.values())) if recorded else (0.0, 0.0)
            last_eval = -1.0
            while not self._stop.is_set():
                frames = {}
                for name, src in sources.items():
                    frame = src.frame_at(t) if recorded else src.latest()
                    if frame is not None:
                        frames[name] = frame
                if not frames:
                    if recorded and t > end:
                        self.status.emit("Recording finished")
                        break
                    if recorded:
                        t += 1.0 / STEP_HZ
                    else:
                        time.sleep(0.01)
                    continue
                now = t if recorded else max(f.timestamp for f in frames.values())
                poses = {name: estimator(f.image) for name, f in frames.items()}
                cadets = self.engine.step(poses, now, {name: f.image for name, f in frames.items()})
                if self._roll_call is not None:
                    names, ranks, heights = self._roll_call
                    self._roll_call = None
                    try:
                        mapping = self.engine.roll_call(names, ranks, heights)
                        self.status.emit(f"Roll call: {len(mapping)} cadets named")
                    except ValueError as exc:
                        self.status.emit(f"Roll call refused: {exc}")
                if now - last_eval >= 0.5:
                    last_eval = now
                    self.engine.evaluate(self.position, self.settings.paces_per_min)
                    self.table.emit(self._rows())
                shown = {}
                for name, f in frames.items():
                    marks = []
                    for c in cadets:
                        pose = c.latest_poses.get(name)
                        if pose is not None:
                            status = None if c.result is None else ("pass" if c.result.passed else "fail")
                            marks.append((pose, c.label, status))
                    shown[name] = (f.image, marks)
                self.frames.emit(shown)
                if recorded:
                    t += 1.0 / STEP_HZ
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            for s in sources.values():
                s.close()

    def _rows(self) -> list[dict]:
        rows = []
        for c in sorted(self.engine.cadets.values(), key=lambda c: (c.slot or "Z", c.track_id)):
            r = c.result
            rows.append(
                {
                    "id": c.track_id,
                    "slot": c.slot or "",
                    "name": c.name or "",
                    "cameras": len(c.latest_poses),
                    "visible": c.visible,
                    "position": "" if r is None or r.detected is None else r.detected.value,
                    "score": None if r is None else r.score,
                    "passed": bool(r and r.passed),
                    "verdict": r.verdict if r else "",
                    "failing": [x.rule.title for x in (r.rules if r else []) if x.status == "fail"],
                }
            )
        return rows
