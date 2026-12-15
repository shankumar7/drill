"""Camera roles, orientation, video files as demo cameras, and the Cameras page swap."""

import os
import time

import cv2
import numpy as np
import pytest

from backend.media.cameras import orient, parse_device, validate_roles
from backend.media.sources import LiveCameraSource


def test_parse_device():
    assert parse_device(" 2 ") == 2
    assert parse_device("rtsp://10.0.0.5/stream") == "rtsp://10.0.0.5/stream"


def test_validate_roles():
    assert validate_roles({"front": "0", "side": "1", "back": "", "corner": ""}) == []
    assert any("both" in p for p in validate_roles({"front": "0", "side": "0"}))
    assert validate_roles({"front": "", "side": ""}) == ["No camera is assigned to any role"]


def test_orient_rotates_and_mirrors():
    img = np.zeros((20, 40, 3), np.uint8)
    img[0, 0] = 255  # top-left marker
    assert orient(img, 90).shape == (40, 20, 3)
    assert orient(img, 180)[19, 39, 0] == 255
    assert orient(img, 0, mirror=True)[0, 39, 0] == 255


def _video(path, frames=20, fps=20.0):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 48))
    for i in range(frames):
        writer.write(np.full((48, 64, 3), i * 10, np.uint8))
    writer.release()


def test_video_file_works_as_a_live_camera_and_loops(tmp_path):
    path = tmp_path / "demo.mp4"
    _video(path, frames=10, fps=20.0)  # 0.5 s long
    cam = LiveCameraSource(str(path), "front", rotation=90)
    try:
        seen = 0
        end = time.time() + 1.5  # three times the video's length
        while time.time() < end:
            frame = cam.latest()
            if frame is not None:
                seen += 1
                assert frame.image.shape == (64, 48, 3)  # rotated
            time.sleep(0.02)
        assert seen > 15  # kept playing after the end of the file
    finally:
        cam.close()


def test_cameras_page_swaps_roles(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets", reason="Qt system libraries not available")
    app = widgets.QApplication.instance() or widgets.QApplication([])  # noqa: F841
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.pages.cameras import CamerasPage
    from desktop.settings import Settings

    settings = Settings(cameras={"front": "0", "side": "1", "back": "", "corner": ""})
    page = CamerasPage(settings)
    front, side = page.cards["0"], page.cards["1"]
    side.role.setCurrentIndex(side.role.findData("front"))  # make camera 1 the front camera
    assert front.role.currentData() == "side"  # camera 0 took over camera 1's old role
    page._save()
    assert settings.cameras["front"] == "1" and settings.cameras["side"] == "0"
    assert Settings.load().cameras["front"] == "1"  # persisted
    page.shutdown()


def test_usb_cameras_are_asked_for_720p_and_files_are_left_alone(monkeypatch):
    from backend.media import cameras

    asked = []

    class Capture:
        def __init__(self, *args):
            self.settings = {}
            asked.append(self.settings)

        def isOpened(self):  # noqa: N802
            return True

        def set(self, key, value):
            self.settings[key] = value

    monkeypatch.setattr(cameras.cv2, "VideoCapture", Capture)
    cameras.open_capture(0)
    cameras.open_capture("take.mp4")
    assert (asked[0][cameras.cv2.CAP_PROP_FRAME_WIDTH], asked[0][cameras.cv2.CAP_PROP_FRAME_HEIGHT]) == (1280, 720)
    assert asked[1] == {}
