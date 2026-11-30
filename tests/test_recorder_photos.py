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
    save_photos(tmp_path, 7, {"front": img, "left": img, "bogus": img})
    assert photo_count(tmp_path, 7) == 2
    loaded = load_photos(tmp_path, 7)
    assert set(loaded) == {"front", "left"} and loaded["front"].shape == img.shape
    assert thumbnail_jpeg(img)[:2] == b"\xff\xd8"
    delete_photos(tmp_path, 7)
    assert photo_count(tmp_path, 7) == 0
