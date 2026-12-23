import json
import time

import cv2
import numpy as np

from backend.media.recorder import MultiCamRecorder, TakeInfo, next_take_dir, safe_name
from backend.store.photos import delete_photos, load_photos, photo_count, save_photos, thumbnail_jpeg


def _fake_camera(path, frames=200, size=(320, 240)):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, size)
    for i in range(frames):
        img = np.full((size[1], size[0], 3), i % 255, np.uint8)
        writer.write(img)
    writer.release()
    return str(path)


def test_take_folders_are_never_reused(tmp_path):
    assert safe_name("Samne Salute!") == "Samne_Salute"
    first = next_take_dir(tmp_path, "Savdhan")
    assert first.name == "take_1"
    first.mkdir(parents=True)
    assert next_take_dir(tmp_path, "Savdhan").name == "take_2"


def test_records_all_cameras_together(tmp_path):
    cams = {"front": _fake_camera(tmp_path / "a.mp4"), "side": _fake_camera(tmp_path / "b.mp4"), "back": "", "corner": "99"}
    rec = MultiCamRecorder(cams, width=0, height=0)
    try:
        assert set(rec.threads) == {"front", "side"}
        assert "corner" in rec.failed  # missing device is reported, the others still record
        folder = rec.start(tmp_path / "out", TakeInfo(drill="Savdhan", cadet="Test"), fps=20)
        time.sleep(1.0)
        assert rec.recording
        saved = rec.stop()
    finally:
        rec.close()
    assert saved == folder and folder.parent.name == "Savdhan"
    meta = json.loads((folder / "take.json").read_text())
    assert meta["finished"] and meta["drill"] == "Savdhan" and set(meta["cameras"]) == {"front", "side"}
    counts = []
    for role in ("front", "side"):
        assert (folder / f"{role}.mp4").exists() and not (folder / f"{role}.part.mp4").exists()
        cap = cv2.VideoCapture(str(folder / f"{role}.mp4"))
        counts.append(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
        cap.release()
        assert (folder / f"{role}_frames.csv").read_text().startswith("frame,capture_time_s")
    # constant frame rate on one clock: both files have (almost) the same length
    assert min(counts) > 10 and abs(counts[0] - counts[1]) <= 3


def test_cadet_photos_round_trip(tmp_path):
    img = np.random.default_rng(0).integers(0, 255, (480, 640, 3), dtype=np.uint8)
    save_photos(tmp_path, 7, {"front": img, "side": img, "bogus": img})
    assert photo_count(tmp_path, 7) == 2
    loaded = load_photos(tmp_path, 7)
    assert set(loaded) == {"front", "side"} and loaded["front"].shape == img.shape
    assert thumbnail_jpeg(img)[:2] == b"\xff\xd8"
    delete_photos(tmp_path, 7)
    assert photo_count(tmp_path, 7) == 0


def test_pose_smoother_removes_jitter_but_follows_motion():
    from backend.pose.skeleton import SCHEMAS, Pose
    from backend.pose.smoothing import PoseSmoother

    n = len(SCHEMAS["halpe26"]) if isinstance(SCHEMAS, dict) else 26
    rng = np.random.default_rng(1)
    base = np.column_stack([rng.uniform(100, 300, n), np.linspace(50, 550, n), np.full(n, 0.9)])
    smoother = PoseSmoother()
    raw_err, smooth_err = [], []
    for i in range(60):  # still cadet, 3 px jitter
        kp = base.copy()
        kp[:, :2] += rng.normal(0, 3, (n, 2))
        out = smoother(Pose(kp, "halpe26", np.array([0, 0, 400, 600.0]), 0.9), i / 30)
        if i > 10:
            raw_err.append(np.abs(kp[:, :2] - base[:, :2]).mean())
            smooth_err.append(np.abs(out.keypoints[:, :2] - base[:, :2]).mean())
    assert np.mean(smooth_err) < 0.6 * np.mean(raw_err)
    moved = base.copy()
    moved[:, 0] += 120  # a fast, large move is followed within a few frames
    for i in range(60, 70):
        out = smoother(Pose(moved, "halpe26", np.array([0, 0, 400, 600.0]), 0.9), i / 30)
    assert np.abs(out.keypoints[:, 0] - moved[:, 0]).mean() < 6


def test_video_encoder_writes_a_playable_h264_file(tmp_path):
    from backend.media.encoder import VideoEncoder

    out = tmp_path / "enc.mp4"
    enc = VideoEncoder(out, 30, (320, 240))
    assert enc.isOpened()
    for i in range(60):
        enc.write(np.full((240, 320, 3), i * 4 % 255, np.uint8))
    enc.release()
    cap = cv2.VideoCapture(str(out))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 60 and enc.dropped == 0
    cap.release()


class _FlakyCamera:
    """A live camera (not a file) whose reads fail at the given read numbers."""

    def __init__(self, fail_at=()):
        self.n, self.fail_at = 0, set(fail_at)

    def isOpened(self):  # noqa: N802 - cv2 API
        return True

    def set(self, *args):
        return True

    def get(self, *args):
        return 30.0

    def release(self):
        pass

    def read(self):
        self.n += 1
        time.sleep(1 / 30)
        if self.n in self.fail_at:
            return False, None
        return True, np.zeros((480, 640, 3), np.uint8)


def _record_with(monkeypatch, tmp_path, camera, seconds):
    import backend.media.recorder as recorder

    monkeypatch.setattr(recorder, "open_capture", lambda device: camera)
    rec = MultiCamRecorder({"front": "0"}, width=640, height=480)
    try:
        rec.start(tmp_path, TakeInfo(drill="Savdhan"), fps=30)
        time.sleep(seconds)
        return rec.stop()
    finally:
        rec.close()


def test_a_few_missed_camera_frames_do_not_lose_the_take(monkeypatch, tmp_path):
    folder = _record_with(monkeypatch, tmp_path, _FlakyCamera(fail_at={30, 31, 55}), seconds=3.0)
    assert (folder / "front.mp4").exists() and not list(folder.glob("*.part.mp4"))
    meta = json.loads((folder / "take.json").read_text(encoding="utf-8"))
    assert meta["finished"] is True
    assert meta["cameras"]["front"]["read_errors"] == 3  # the gap is recorded, not hidden
    assert meta["cameras"]["front"]["repeated_frames"] >= 1


def test_a_camera_stall_longer_than_a_second_still_rejects_the_take(monkeypatch, tmp_path):
    import pytest

    stall = set(range(30, 30 + 45))  # ~1.5 s without a picture
    with pytest.raises(OSError, match="incomplete"):
        _record_with(monkeypatch, tmp_path, _FlakyCamera(fail_at=stall), seconds=4.0)


def test_a_gap_is_filled_with_the_picture_before_it(monkeypatch):
    """Never with one that had not happened yet: the cadet would seem to hold it all along."""
    import threading
    from unittest.mock import Mock

    import numpy as np

    from backend.media import recorder

    camera = recorder._CameraThread.__new__(recorder._CameraThread)
    pictures = [np.full((10, 10, 3), i, np.uint8) for i in (1, 2)]
    camera.is_file, camera.rotation, camera.mirror, camera.t0, camera.fps = False, 0, False, 0.0, 30
    camera.stats = recorder.CameraStats("front", "fake", 10, 10)
    camera.lock, camera.log, camera.writer, camera.damage, camera.latest = threading.Lock(), Mock(), Mock(), False, None
    camera.stop_event, camera.cap = Mock(), Mock()
    camera.stop_event.is_set.side_effect = [False, False, True]
    camera.cap.read.side_effect = [(True, p) for p in pictures]
    monkeypatch.setattr(recorder.time, "monotonic", Mock(side_effect=[0.0, 0.9]))
    camera._capture()
    written = [int(call.args[0][0, 0, 0]) for call in camera.writer.write.call_args_list]
    assert written == [1] * 27 + [2]
