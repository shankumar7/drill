"""Record up to four connected cameras at the same time, for building a drill dataset.

Each camera is read on its own thread and written to its own MP4. All cameras share
one clock, and every file is written at a constant frame rate: a frame that
arrived late is repeated and surplus frames are dropped, so second *t* of
``front.mp4`` shows the same moment as second *t* of ``side.mp4``. The real
capture time of every frame is also logged next to the video.

Output layout (the same as the shared footage, so the evaluator and
``scripts/inventory_footage.py`` read recordings directly)::

    <root>/Dataset/<Drill_Name>/take_<N>/front.mp4, side.mp4, back.mp4, corner.mp4
                                         take.json             (who, what, when, cameras)
                                         <role>_frames.csv     (frame, capture time)

Safety: a take folder is never reused (the next free ``take_N`` is chosen),
videos are written as ``*.part.mp4`` and renamed only when the file is closed
properly, and recording refuses to start when the disk is nearly full.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from backend.media.encoder import VideoEncoder
from backend.media.cameras import open_capture, orient, parse_device

MIN_FREE_GB = 2.0  # refuse to record with less free space than this
# A camera that misses a frame now and then (normal for several USB cameras) is filled
# with its previous frame on the shared clock. A gap longer than this means the camera
# stalled: the take's timing can no longer be trusted, so the take is rejected.
MAX_GAP_S = 1.0


def safe_name(text: str) -> str:
    """Folder-safe drill name: 'Samne Salute' -> 'Samne_Salute'."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", text.strip()).strip("_")
    return name or "Unnamed"


def next_take_dir(root: str | Path, drill: str) -> Path:
    """``<root>/Dataset/<Drill>/take_N`` for the first N not used yet."""
    base = Path(root) / "Dataset" / safe_name(drill)
    n = 1
    while (base / f"take_{n}").exists():
        n += 1
    return base / f"take_{n}"


def free_gb(path: str | Path) -> float:
    path = Path(path)
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free / 1e9


@dataclass
class CameraStats:
    role: str
    device: str
    width: int = 0
    height: int = 0
    captured: int = 0
    written: int = 0
    dropped: int = 0  # frames lost because the encoder fell behind
    read_errors: int = 0  # camera reads that returned no picture while recording
    repeated: int = 0  # frames filled with the previous picture to keep the clock
    error: str = ""


class _CameraThread:
    def __init__(self, role: str, device: str, rotation: int, mirror: bool, width: int, height: int) -> None:
        self.role = role
        self.rotation = rotation
        self.mirror = mirror
        self.stats = CameraStats(role, device)
        self.is_file = Path(device).is_file()  # a video file stands in for a camera (demo / tests)
        self.cap = open_capture(parse_device(device))
        if not self.cap.isOpened():
            raise RuntimeError(f"{role} camera ({device}) cannot be opened")
        if width and height:
            # compressed video: three uncompressed HD streams can exceed the USB bandwidth
            self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.file_fps = (self.cap.get(cv2.CAP_PROP_FPS) or 30.0) if self.is_file else 0.0
        ok, frame = self.cap.read()
        if not ok or frame is None:
            self.cap.release()
            raise RuntimeError(f"{role} camera ({device}) gives no picture")
        frame = orient(frame, rotation, mirror)
        self.stats.height, self.stats.width = frame.shape[:2]
        self.latest: np.ndarray | None = frame
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.writer = None  # VideoEncoder (ffmpeg, NVENC) or cv2.VideoWriter
        self.part_path: Path | None = None
        self.final_path: Path | None = None
        self.log = None
        self.t0 = 0.0
        self.fps = 30.0
        self.thread = threading.Thread(target=self._loop, name=f"record-{role}", daemon=True)
        self.thread.start()

    # -- recording ---------------------------------------------------------
    def begin(self, folder: Path, t0: float, fps: float) -> None:
        self.final_path = folder / f"{self.role}.mp4"
        self.part_path = folder / f"{self.role}.part.mp4"
        writer = VideoEncoder(self.part_path, fps, (self.stats.width, self.stats.height))
        if not writer.isOpened():  # no ffmpeg: fall back to OpenCV's own writer
            writer = cv2.VideoWriter(
                str(self.part_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (self.stats.width, self.stats.height)
            )
        if not writer.isOpened():
            raise RuntimeError(f"Cannot write {self.part_path}")
        try:
            log = (folder / f"{self.role}_frames.csv").open("w", encoding="utf-8")
            log.write("frame,capture_time_s\n")
        except OSError:
            writer.release()
            raise
        with self.lock:
            self.t0, self.fps = t0, fps
            self.stats.captured = self.stats.written = self.stats.dropped = 0
            self.stats.read_errors = self.stats.repeated = 0
            self.damage = False
            self.log = log
            self.writer = writer

    def end(self, stop_time=None) -> Path | None:
        with self.lock:
            writer, log, self.writer, self.log = self.writer, self.log, None, None
            if writer is not None and self.stats.written and self.latest is not None:
                # a camera that stalled near the end is padded with its last frame,
                # so every file of the take has the same length
                target = int(((stop_time or time.monotonic()) - self.t0) * self.fps)
                if target - self.stats.written > MAX_GAP_S * self.fps:
                    self.damage = True
                    target = self.stats.written
                while self.stats.written < target:
                    writer.write(self.latest)
                    self.stats.written += 1
        if writer is None:
            return None
        writer.release()
        self.stats.dropped = getattr(writer, "dropped", 0)
        log.close()
        if self.stats.written == 0:
            raise OSError(f"{self.role}: no frames")
        if self.damage or self.stats.dropped or getattr(writer, "failed", False):
            raise OSError(f"{self.role}: incomplete recording")
        self.part_path.replace(self.final_path)
        return self.final_path

    def _loop(self) -> None:
        try:
            self._capture()
        finally:
            self.cap.release()

    def _capture(self) -> None:
        while not self.stop_event.is_set():
            ok, frame = self.cap.read()
            now = time.monotonic()
            if not ok and self.is_file:  # loop the stand-in video
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            if self.is_file:
                time.sleep(1.0 / self.file_fps)
            if not ok or frame is None:
                # One missed read is not damage: the next frame fills the gap. Only a
                # stall longer than MAX_GAP_S (checked when writing) rejects the take.
                if self.writer is not None:
                    self.stats.read_errors += 1
                self.stats.error = "no picture"
                time.sleep(0.02)
                continue
            self.stats.error = ""
            frame = orient(frame, self.rotation, self.mirror)
            if frame.shape[0] != self.stats.height or frame.shape[1] != self.stats.width:
                frame = cv2.resize(frame, (self.stats.width, self.stats.height))
            with self.lock:
                before, self.latest = self.latest, frame
                if self.writer is not None:
                    t = now - self.t0
                    try:
                        self.log.write(f"{self.stats.captured},{t:.4f}\n")
                    except OSError:
                        self.damage = True
                        continue
                    if t * self.fps - self.stats.written > MAX_GAP_S * self.fps:
                        self.damage = True
                        continue
                    self.stats.captured += 1
                    # constant frame rate on the shared clock: repeat or drop frames
                    target = int(t * self.fps) + 1
                    self.stats.repeated += max(0, target - self.stats.written - 1)
                    while self.stats.written < target:
                        # a gap shows the picture from before it, never one that had not happened yet
                        self.writer.write(frame if self.stats.written == target - 1 or before is None else before)
                        self.stats.written += 1

    def preview(self) -> np.ndarray | None:
        with self.lock:
            return None if self.latest is None else self.latest.copy()

    def close(self) -> None:
        self.end()
        self.stop_event.set()
        self.thread.join(timeout=2.0)


@dataclass
class TakeInfo:
    drill: str
    cadet: str = ""
    cadet_id: int | None = None
    instructor: str = ""
    notes: str = ""
    extra: dict = field(default_factory=dict)


class MultiCamRecorder:
    """Open cameras for preview, then record them all together.

    ``cameras``: role -> device ("0", "1", "rtsp://…"); empty devices are skipped.
    Cameras that cannot be opened are reported in ``failed`` and the rest still work.
    """

    def __init__(
        self, cameras: dict[str, str], *, rotation: dict[str, int] | None = None, mirror: dict[str, bool] | None = None,
        width: int = 1280, height: int = 720,
    ) -> None:  # fmt: skip
        self.threads: dict[str, _CameraThread] = {}
        self.failed: dict[str, str] = {}
        rotation, mirror = rotation or {}, mirror or {}
        opened = [None] * len(cameras)

        def open_one(i: int, role: str, device: str) -> None:
            try:
                opened[i] = _CameraThread(role, device, int(rotation.get(role, 0)), bool(mirror.get(role, False)), width, height)
            except Exception as exc:  # noqa: BLE001 - shown to the operator
                self.failed[role] = str(exc)

        workers = [
            threading.Thread(target=open_one, args=(i, role, device.strip()))
            for i, (role, device) in enumerate(cameras.items())
            if device and device.strip()
        ]
        for w in workers:  # cameras start in parallel (each takes ~1 s on DirectShow)
            w.start()
        for w in workers:
            w.join()
        for cam in opened:
            if cam is not None:
                self.threads[cam.role] = cam
        self.folder: Path | None = None
        self.started_at: float | None = None
        self._info: TakeInfo | None = None
        self._fps = 30.0
        self._started_iso = ""

    @property
    def recording(self) -> bool:
        return self.started_at is not None

    def elapsed(self) -> float:
        return 0.0 if self.started_at is None else time.monotonic() - self.started_at

    def previews(self) -> dict[str, np.ndarray | None]:
        return {role: cam.preview() for role, cam in self.threads.items()}

    def stats(self) -> dict[str, CameraStats]:
        return {role: cam.stats for role, cam in self.threads.items()}

    def start(self, root: str | Path, info: TakeInfo, fps: float = 30.0) -> Path:
        if not self.threads:
            raise RuntimeError("No camera is open")
        if self.recording:
            raise RuntimeError("Already recording")
        space = free_gb(root)
        if space < MIN_FREE_GB:
            raise RuntimeError(f"Only {space:.1f} GB free on the disk; free at least {MIN_FREE_GB:.0f} GB first")
        folder = next_take_dir(root, info.drill)
        folder.mkdir(parents=True)
        t0 = time.monotonic()
        try:
            for cam in self.threads.values():
                cam.begin(folder, t0, fps)
        except Exception:
            self._finish()
            raise
        self.folder, self.started_at, self._info, self._fps = folder, t0, info, fps
        self._started_iso = datetime.now().isoformat(timespec="seconds")
        try:
            self._write_meta(finished=False)
        except Exception:
            self.folder = self.started_at = None
            self._finish()
            raise
        return folder

    def stop(self) -> Path | None:
        if not self.recording:
            return None
        duration = self.elapsed()
        try:
            self._finish()
            self._write_meta(finished=True, duration=duration)
            return self.folder
        finally:
            self.folder = self.started_at = None

    def _finish(self):
        stop = time.monotonic()
        with ThreadPoolExecutor(max_workers=len(self.threads)) as pool:
            jobs = [pool.submit(cam.end, stop) for cam in self.threads.values()]
            for job in jobs:
                job.result()

    def _write_meta(self, finished: bool, duration: float = 0.0) -> None:
        info = self._info
        meta = {
            "drill": info.drill,
            "cadet": info.cadet,
            "cadet_id": info.cadet_id,
            "instructor": info.instructor,
            "notes": info.notes,
            "started": self._started_iso,
            "finished": finished,
            "duration_s": round(duration, 2),
            "fps": self._fps,
            "cameras": {
                role: {
                    "device": s.device, "width": s.width, "height": s.height,
                    "frames_captured": s.captured, "frames_written": s.written,
                    "read_errors": s.read_errors, "repeated_frames": s.repeated,
                    "camera_fps": round(s.captured / duration, 1) if duration else None,
                }
                for role, s in self.stats().items()
            },
            **info.extra,
        }  # fmt: skip
        tmp = self.folder / "take.tmp"
        tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        tmp.replace(self.folder / "take.json")

    def close(self) -> None:
        try:
            self.stop()
        finally:
            self._close_all()

    def _close_all(self):
        closers = [threading.Thread(target=cam.close, daemon=True) for cam in self.threads.values()]
        for c in closers:  # release all cameras at once
            c.start()
        for c in closers:
            c.join(5.0)
        self.threads.clear()
