import numpy as np
import pytest

from backend.drill.features import compute
from backend.pose.skeleton import Pose
from tests.test_drill_rules import front, profile


def test_halpe_hidden_heels_are_not_ankles():
    pose = Pose(np.pad(front().keypoints, ((0, 9), (0, 0))), "halpe26")
    assert "heel_gap_cm" not in compute(pose)


def test_both_wrists_must_be_behind():
    p = profile(hands_behind=True)
    p.xy("left_wrist")[0] = 300
    p.xy("right_wrist")[0] = 380
    assert compute(p)["wrists_behind_hip_cm"] < 7


def test_failed_metadata_rolls_back_all_cameras(tmp_path, monkeypatch):
    from backend.media.recorder import MultiCamRecorder, TakeInfo
    from unittest.mock import Mock
    rec = MultiCamRecorder({})
    rec.threads = {"front": Mock(), "side": Mock()}
    monkeypatch.setattr(rec, "_write_meta", Mock(side_effect=OSError("full")))
    with pytest.raises(OSError):
        rec.start(tmp_path, TakeInfo("Savdhan"))
    assert not rec.recording
    for cam in rec.threads.values():
        cam.end.assert_called_once()


def test_startup_does_not_wait_for_optional_coach(monkeypatch):
    from desktop.startup import StartupLoader
    from desktop.settings import Settings
    from unittest.mock import Mock
    loader = StartupLoader(Settings(coach_ai=True))
    coach = Mock()
    monkeypatch.setattr(loader, "_load_pose", Mock())
    monkeypatch.setattr(loader, "_load_coach", coach, raising=False)
    loader.run()
    coach.assert_not_called()


def test_short_views_do_not_combine_to_pass():
    from backend.drill.evaluator import Observation, Hold, evaluate_hold
    from backend.drill.rules import Position
    obs = [Observation(i, v, front()) for v in ("a", "b") for i in range(3)]
    result = evaluate_hold(Hold(0, 2, obs), Position.SAVDHAN)
    assert result.confidence == 0 and result.verdict == "NOT EVALUABLE"


def test_encoder_releases_after_pipe_failure():
    import queue
    from unittest.mock import Mock
    from backend.media.encoder import VideoEncoder
    enc = VideoEncoder.__new__(VideoEncoder)
    enc.queue = Mock()
    enc.queue.put.side_effect = queue.Full()
    enc.proc = Mock(returncode=1, stderr=None)
    enc.thread = Mock()
    enc.failed = False
    enc.release()
    assert enc.failed and enc.queue.put.call_args.kwargs["timeout"] > 0


def test_pose_schema_change_does_not_score_a_transition():
    from backend.drill.evaluator import _motion
    pose = Pose(np.pad(front().keypoints, ((0, 9), (0, 0))), "halpe26")
    assert np.isinf(_motion(front(), pose))


def test_out_of_order_results_and_departed_cadet():
    from backend.drill.evaluator import Observation
    from desktop.workers import recent_history
    rows = [Observation(t, v, front()) for t, v in [(9.8, "front"), (2, "front"), (8, "side")]]
    assert list(recent_history(rows, 10, 6, set())) == [rows[0]]
    assert not recent_history(rows, 10, 6, {"front"})


def test_vectorised_motion_matches_percentile():
    from backend.drill.evaluator import _motion
    a, b = front(), front(arm_out_cm=50)
    ok = a.keypoints[:, 2] > .4
    delta = a.keypoints[ok, :2] - b.keypoints[ok, :2]
    assert _motion(a, b) == pytest.approx(np.percentile(np.linalg.norm(delta, axis=1), 85) / a.height_px)
