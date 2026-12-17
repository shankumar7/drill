"""Hardware video encoding off the capture path.

Frames go through a bounded queue to a writer thread that feeds an ``ffmpeg`` process
(NVIDIA NVENC on the GPU, x264 as the fallback). Encoding therefore never runs in the camera
thread or the Python process, so four cameras can record side by side without dropped frames.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
from pathlib import Path

import numpy as np

LOGGER = logging.getLogger(__name__)
_codec_choice: str | None = None


def ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return None


def _codec_args(codec: str) -> list[str]:
    if codec == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]


def pick_codec(exe: str) -> str:
    """NVENC if this PC's GPU can encode with it (tested once), else x264."""
    global _codec_choice
    if _codec_choice is None:
        probe = subprocess.run(
            [exe, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=256x144:d=0.1", *_codec_args("h264_nvenc"),
             "-pix_fmt", "yuv420p", "-f", "null", "-"],
            capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )  # fmt: skip
        _codec_choice = "h264_nvenc" if probe.returncode == 0 else "libx264"
        LOGGER.info("Video encoder: %s", _codec_choice)
    return _codec_choice


class VideoEncoder:
    """Drop-in for ``cv2.VideoWriter`` (write / release / isOpened) that encodes in ffmpeg."""

    def __init__(self, path: str | Path, fps: float, size: tuple[int, int], queue_frames: int = 90) -> None:
        self.path = Path(path)
        self.dropped = 0
        self.failed = False
        self.proc = None
        exe = ffmpeg_exe()
        if exe is None:
            return
        w, h = size
        self.proc = subprocess.Popen(
            [exe, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps:g}",
             "-i", "-", *_codec_args(pick_codec(exe)), "-pix_fmt", "yuv420p", "-f", "mp4", str(self.path)],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
        self.size = size
        self.queue: queue.Queue = queue.Queue(maxsize=queue_frames)
        self.thread = threading.Thread(target=self._pump, name=f"encode-{self.path.stem}", daemon=True)
        self.thread.start()

    def isOpened(self) -> bool:  # noqa: N802 - mirrors cv2.VideoWriter
        return self.proc is not None and self.proc.poll() is None

    def write(self, frame: np.ndarray) -> None:
        try:
            self.queue.put_nowait(frame)
        except queue.Full:
            self.dropped += 1  # the encoder fell behind: lose a frame rather than stall the camera

    def _pump(self) -> None:
        stdin = self.proc.stdin
        try:
            while True:
                frame = self.queue.get()
                if frame is None:
                    break
                stdin.write(np.ascontiguousarray(frame).tobytes())
        except (BrokenPipeError, OSError):
            self.failed = True
            LOGGER.warning("Encoder pipe closed early for %s", self.path)
        finally:
            try:
                stdin.close()
            except OSError:
                pass

    def release(self) -> None:
        if self.proc is None:
            return
        try:
            self.queue.put(None, timeout=2)
        except queue.Full:
            self.failed = True
            self.proc.kill()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            self.failed = True
            self.proc.kill()
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.failed |= self.proc.returncode != 0
        err = self.proc.stderr.read().decode("utf-8", "replace").strip() if self.proc.stderr else ""
        if self.proc.returncode not in (0, None) and err:
            LOGGER.warning("ffmpeg: %s", err[-300:])
        self.proc = None
