"""Frame sources with real timestamps: recorded files and live cameras.

Every frame carries a timestamp in seconds on a shared session clock. For a
recording that is ``frame_index / fps + offset`` (the offset comes from audio
synchronisation), so replays are deterministic. For a live camera it is the
monotonic time of capture relative to session start.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np


@dataclass(slots=True)
class Frame:
    view: str
    index: int
    timestamp: float  # seconds on the session clock
    image: np.ndarray


class VideoFileSource:
    """A recorded camera view. ``offset`` shifts it onto the session clock."""

    def __init__(self, path: str | Path, view: str, offset: float = 0.0) -> None:
        self.path = Path(path)
        self.view = view
        self.offset = offset
        self._cap = cv2.VideoCapture(str(self.path))
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open video {self.path}")
        self.fps = self._cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.frame_count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.size = (int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        self._next = 0

    @property
    def duration(self) -> float:
        return self.frame_count / self.fps

    @property
    def start(self) -> float:
        return self.offset

    @property
    def end(self) -> float:
        return self.offset + self.duration

    def frame_at(self, t: float) -> Frame | None:
        """Frame showing session time ``t`` (None outside the recording)."""
        index = int(round((t - self.offset) * self.fps))
        if index < 0 or index >= self.frame_count:
            return None
        if index != self._next:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, image = self._cap.read()
        if not ok:
            return None
        self._next = index + 1
        return Frame(self.view, index, index / self.fps + self.offset, image)

    def close(self) -> None:
        self._cap.release()


class LiveCameraSource:
    """A live camera (USB index or RTSP/HTTP URL) read on its own thread.

    Only the newest frame is kept, so a slow consumer never builds up latency.
    ``rotation`` (clockwise degrees) and ``mirror`` fix cameras mounted on their
    side or mirrored webcams. A video *file* given as the device plays at its
    real speed and loops, so live mode can be demonstrated without cameras.
    """

    def __init__(
        self, device: int | str, view: str, clock_start: float | None = None, rotation: int = 0, mirror: bool = False,
        on_frame: Callable[[], None] | None = None,
    ) -> None:
        from backend.media.cameras import open_capture

        stuck = self._STUCK.get(str(device))
        if stuck is not None and stuck.is_alive():
            raise RuntimeError(f"Camera {device!r} is still held by a read that never returned: unplug it and plug it in again, or restart the app")
        self.device = device
        self.view = view
        self.rotation = rotation
        self.mirror = mirror
        self._on_frame = on_frame  # called from the camera thread as each frame arrives
        self.clock_start = time.monotonic() if clock_start is None else clock_start
        self._is_file = isinstance(device, str) and Path(device).is_file()
        self._cap = open_capture(device)
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open camera {device!r}")
        self._file_fps = (self._cap.get(cv2.CAP_PROP_FPS) or 30.0) if self._is_file else 0.0
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._latest: Frame | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.dropped = 0
        self.consecutive_failures = 0
        self.failure_threshold = 10
        self._offline = False
        self._last_ok = time.monotonic()
        self._thread = threading.Thread(target=self._loop, name=f"camera-{view}", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        from backend.media.cameras import orient

        index = 0
        while not self._stop.is_set():
            ok, image = self._cap.read()
            if not ok and self._is_file:  # demo camera: loop the video
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            stamp = time.monotonic() - self.clock_start
            if not ok:
                with self._lock:
                    self.consecutive_failures += 1
                    self._offline = self.consecutive_failures >= self.failure_threshold
                time.sleep(0.05)
                continue
            with self._lock:
                self.consecutive_failures = 0
                self._offline = False
                self._last_ok = time.monotonic()
            image = orient(image, self.rotation, self.mirror)
            with self._lock:
                if self._latest is not None:
                    self.dropped += 1
                self._latest = Frame(self.view, index, stamp, image)
            index += 1
            if self._on_frame is not None:
                self._on_frame()
            if self._is_file:
                time.sleep(1.0 / self._file_fps)

    def latest(self) -> Frame | None:
        """Newest frame not yet taken (None if nothing new arrived)."""
        with self._lock:
            frame, self._latest = self._latest, None
        return frame

    _STUCK: dict = {}  # device -> reader thread that did not end

    STALL_S = 2.0  # no picture for this long, even without a read error: the feed is frozen

    @property
    def online(self) -> bool:
        return self.health != "offline"

    @property
    def health(self) -> str:
        with self._lock:
            if self._offline or time.monotonic() - self._last_ok > self.STALL_S:
                return "offline"
            if self.consecutive_failures:
                return "unstable"
            return "online"

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5.0)
        if not self._thread.is_alive():
            self._cap.release()
        else:
            self._STUCK[str(self.device)] = self._thread
