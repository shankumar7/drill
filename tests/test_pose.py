import threading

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


def test_box_tracker_detects_only_every_n_frames():
    import numpy as np

    from backend.pose.estimators import BoxTracker, RtmPoseEstimator

    class FakeModel:
        detections = 0

        def det_model(self, image):
            self.detections += 1
            return np.array([[10, 10, 90, 190]], dtype=np.float32)

        def pose_model(self, image, bboxes):
            kp = np.array([[[20 + i, 30 + i] for i in range(26)]], dtype=np.float32)
            return kp, np.full((1, 26), 0.9, dtype=np.float32)

    est = RtmPoseEstimator.__new__(RtmPoseEstimator)
    est.model = FakeModel()
    tracker = BoxTracker(est, detect_every=4)
    image = np.zeros((200, 100, 3), dtype=np.uint8)
    for _ in range(8):
        assert len(tracker(image)) == 1
    assert est.model.detections == 2  # frames 0 and 4


def test_tensorrt_sessions_run_one_at_a_time():
    import threading
    import time

    from backend.pose.estimators import _Serialised

    class Session:
        active = peak = 0

        def run(self):
            Session.active += 1
            Session.peak = max(Session.peak, Session.active)
            time.sleep(0.02)
            Session.active -= 1

    wrapped = _Serialised(Session())
    threads = [threading.Thread(target=wrapped.run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert Session.peak == 1


def test_background_detection_never_holds_up_a_frame():
    from concurrent.futures import ThreadPoolExecutor

    from backend.pose.estimators import BoxTracker, RtmPoseEstimator

    release = threading.Event()

    class SlowDetector:
        calls = 0
        boxes = [[10, 10, 90, 190]]

        def det_model(self, image):
            self.calls += 1
            if self.calls > 1:
                release.wait(5)  # still running while more frames arrive
            return np.array(self.boxes, dtype=np.float32)

        def pose_model(self, image, bboxes):
            kp = np.array([[[20 + i, 30 + i] for i in range(26)]] * len(bboxes), dtype=np.float32)
            return kp, np.full((len(bboxes), 26), 0.9, dtype=np.float32)

    est = RtmPoseEstimator.__new__(RtmPoseEstimator)
    est.model = SlowDetector()
    image = np.zeros((200, 100, 3), dtype=np.uint8)
    with ThreadPoolExecutor(max_workers=1) as background:
        tracker = BoxTracker(est, detect_every=2, background=background)
        assert len(tracker(image)) == 1  # nobody tracked yet: this one waits
        est.model.boxes = [[10, 10, 90, 190], [0, 0, 5, 5]]  # someone new walks in
        for _ in range(4):
            assert len(tracker(image)) == 1 and not tracker.last_detected
        release.set()
        tracker.pending.result(5)
        tracker(image)
        assert tracker.last_detected and len(tracker.boxes) == 2


def test_live_scoring_can_run_in_another_process():
    import pickle

    from backend.drill.evaluator import judge_window
    from backend.drill.rules import Position

    call = (judge_window, [], Position.SAVDHAN, 170.0, 120.0)
    function, *args = pickle.loads(pickle.dumps(call))
    assert function(*args) is None
