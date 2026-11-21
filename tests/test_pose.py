import numpy as np

from backend.pose.estimators import PoseCache
from backend.pose.skeleton import COCO17, Pose


def standing_pose():
    k = np.zeros((17, 3))
    # joints not listed below are undetected (confidence 0)
    pts = {"nose": (100, 20), "left_ankle": (110, 200), "right_ankle": (90, 200), "left_shoulder": (115, 50), "right_shoulder": (85, 50)}
    for name, (x, y) in pts.items():
        k[COCO17.index(name)] = (x, y, 0.9)
    return Pose(k, "coco17", np.array([80, 10, 120, 205]), 0.9)


def test_named_joints_and_scale():
    p = standing_pose()
    assert p.has("nose", "left_ankle")
    assert not p.has("left_heel")  # COCO has no heels: rules must report not-evaluable
    np.testing.assert_allclose(p.foot_point, [100, 200])
    assert 180 < p.height_px < 210


def test_pose_cache_round_trip(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake video bytes")
    cache = PoseCache(tmp_path / "cache")
    assert cache.load(video, "yolo:test") is None
    cache.save(video, "yolo:test", "coco17", {0: [standing_pose()], 1: []})
    loaded = cache.load(video, "yolo:test")
    assert set(loaded) == {0, 1} and loaded[1] == []
    np.testing.assert_allclose(loaded[0][0].keypoints, standing_pose().keypoints, atol=0.01)
    assert cache.load(video, "other-model") is None
