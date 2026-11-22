"""Rule engine on synthetic poses: correct positions pass, specific errors fail."""

import numpy as np

from backend.drill.evaluator import Observation, evaluate, find_holds, main_result
from backend.drill.features import Facing, compute, facing
from backend.drill.rules import Position
from backend.pose.skeleton import COCO17, Pose

H = 500.0  # pixel height of a 172 cm cadet -> 2.9 cm per px
CM = H / 172.0


def make(points: dict[str, tuple[float, float]]) -> Pose:
    k = np.zeros((17, 3))
    for name, (x, y) in points.items():
        k[COCO17.index(name)] = (x, y, 0.95)
    xs, ys = k[k[:, 2] > 0, 0], k[k[:, 2] > 0, 1]
    return Pose(k, "coco17", np.array([xs.min(), ys.min() - 30, xs.max(), ys.max()]), 0.95)


def front(ankle_gap_cm=12.0, arm_out_cm=8.0, salute=False, wrists_behind=False):
    """Cadet facing the camera (their left shoulder on the image's right)."""
    cx, top = 300.0, 100.0
    y = lambda frac: top + frac * H  # noqa: E731
    half_sh, half_hip = 20 * CM, 15 * CM
    pts = {
        "nose": (cx, y(0.06)), "left_eye": (cx + 3 * CM, y(0.05)), "right_eye": (cx - 3 * CM, y(0.05)),
        "left_shoulder": (cx + half_sh, y(0.18)), "right_shoulder": (cx - half_sh, y(0.18)),
        "left_hip": (cx + half_hip, y(0.50)), "right_hip": (cx - half_hip, y(0.50)),
        "left_knee": (cx + 6 * CM, y(0.73)), "right_knee": (cx - 6 * CM, y(0.73)),
        "left_ankle": (cx + ankle_gap_cm / 2 * CM, y(0.96)), "right_ankle": (cx - ankle_gap_cm / 2 * CM, y(0.96)),
        "left_elbow": (cx + half_sh + 2 * CM, y(0.36)), "left_wrist": (cx + half_hip + arm_out_cm * CM, y(0.50)),
        "right_elbow": (cx - half_sh - 2 * CM, y(0.36)), "right_wrist": (cx - half_hip - arm_out_cm * CM, y(0.50)),
    }  # fmt: skip
    if salute:  # upper arm out level with the shoulder, hand up at the right eyebrow
        pts["right_elbow"] = (cx - half_sh - 28 * CM, y(0.18))
        pts["right_wrist"] = (cx - 6 * CM, y(0.07))
    if wrists_behind:
        pts["left_wrist"], pts["right_wrist"] = (cx + 3 * CM, y(0.48)), (cx - 3 * CM, y(0.48))
    return make(pts)


def profile(knee_bend_cm=0.0, lean_cm=0.0, hands_behind=False):
    """Cadet side-on, facing image-left, left side towards the camera."""
    cx, top = 300.0, 100.0
    y = lambda frac: top + frac * H  # noqa: E731
    pts = {
        "nose": (cx - 10 * CM + lean_cm * CM, y(0.06)), "left_ear": (cx + lean_cm * CM, y(0.06)),
        "left_shoulder": (cx + lean_cm * CM, y(0.18)), "right_shoulder": (cx + 2 * CM + lean_cm * CM, y(0.18)),
        "left_hip": (cx, y(0.50)), "right_hip": (cx + 2 * CM, y(0.50)),
        "left_knee": (cx - knee_bend_cm * CM, y(0.73)), "right_knee": (cx + 2 * CM - knee_bend_cm * CM, y(0.73)),
        "left_ankle": (cx, y(0.96)), "right_ankle": (cx + 2 * CM, y(0.96)),
        "left_elbow": (cx, y(0.36)), "left_wrist": (cx, y(0.50)),
        "right_elbow": (cx + 2 * CM, y(0.36)), "right_wrist": (cx + 2 * CM, y(0.50)),
    }  # fmt: skip
    if hands_behind:
        pts["left_wrist"], pts["right_wrist"] = (cx + 12 * CM, y(0.50)), (cx + 13 * CM, y(0.50))
    return make(pts)


def hold(front_pose, profile_pose, seconds=2.0, fps=15):
    obs = []
    for i in range(int(seconds * fps)):
        obs.append(Observation(i / fps, "front", front_pose))
        obs.append(Observation(i / fps, "side", profile_pose))
    return obs


def statuses(result):
    return {r.rule.id: r.status for r in result.rules}


def test_facing_is_read_from_the_pose():
    assert facing(front()) == Facing.FRONT
    assert facing(profile()) == Facing.PROFILE


def test_body_scale_units():
    f = compute(front(ankle_gap_cm=30.5))
    assert abs(f["ankle_gap_cm"] - 30.5) < 1.0


def test_correct_savdhan_passes():
    [result] = evaluate(hold(front(), profile()), Position.SAVDHAN)
    s = statuses(result)
    for rule in ("heels_together", "left_knee_braced", "right_knee_braced", "left_arm_at_seam", "body_upright"):
        assert s[rule] == "pass", (rule, s)
    assert s["feet_30_degrees"] == "not_evaluable"  # COCO model has no toe points
    assert s["fists_closed"] == "not_measurable"
    assert result.detected == Position.SAVDHAN and result.passed


def test_savdhan_errors_are_caught():
    [result] = evaluate(hold(front(ankle_gap_cm=35, arm_out_cm=30), profile(knee_bend_cm=12, lean_cm=25)), Position.SAVDHAN)
    s = statuses(result)
    assert s["heels_together"] == "fail"
    assert s["left_arm_at_seam"] == "fail"
    assert s["left_knee_braced"] in ("fail", "marginal")
    assert s["body_upright"] == "fail"
    assert not result.passed


def test_vishram_recognised_and_scored():
    [result] = evaluate(hold(front(ankle_gap_cm=31, wrists_behind=True), profile(hands_behind=True)), Position.VISHRAM)
    s = statuses(result)
    assert result.detected == Position.VISHRAM
    assert s["heel_gap_12in"] == "pass" and s["hands_behind_back"] == "pass"


def test_salute_recognised():
    obs = [Observation(i / 15, "front", front(salute=True)) for i in range(30)]
    [result] = evaluate(obs, None)
    assert result.position == Position.SALUTE
    s = statuses(result)
    assert s["salute_upper_arm_level"] == "pass" and s["salute_hand_at_eyebrow"] == "pass"


def test_holds_are_separated_by_movement():
    still_a, still_b = front(), front(ankle_gap_cm=31, wrists_behind=True)
    obs = [Observation(i / 15, "front", still_a) for i in range(30)]
    for i in range(30, 45):  # moving: shift the whole body sideways 3 px per frame
        p = front()
        p.keypoints[:, 0] += (i - 29) * 3
        obs.append(Observation(i / 15, "front", p))
    obs += [Observation(i / 15, "front", still_b) for i in range(45, 75)]
    holds = find_holds(obs)
    assert len(holds) == 2
    assert holds[0].end < 2.2 and holds[1].start > 2.8


def test_main_result_prefers_commanded_position():
    obs = [Observation(i / 15, "front", front()) for i in range(60)]  # long savdhan
    later = front(ankle_gap_cm=31, wrists_behind=True)
    for i in range(60, 75):
        p = front()
        p.keypoints[:, 0] += (i - 59) * 3
        obs.append(Observation(i / 15, "front", p))
    obs += [Observation(i / 15, "front", later) for i in range(75, 100)]  # shorter vishram
    results = evaluate(obs, Position.VISHRAM)
    assert main_result(results, Position.VISHRAM).detected == Position.VISHRAM


# ---------------------------------------------------------------- loopholes


def test_wrong_position_never_passes():
    [result] = evaluate(hold(front(), profile()), Position.VISHRAM)  # cadet holds Savdhan
    assert result.detected == Position.SAVDHAN
    assert result.verdict == "WRONG POSITION" and not result.passed


def test_too_few_checks_judged_is_incomplete_not_pass():
    # only a front camera, and it sees the cadet from the knees up: ankles missing
    pose = front()
    for name in ("left_ankle", "right_ankle", "left_knee", "right_knee"):
        pose.keypoints[pose._index[name], 2] = 0.0
    obs = [Observation(i / 15, "front", pose) for i in range(30)]
    [result] = evaluate(obs, Position.SAVDHAN)
    assert "heels_together" in result.missing_essentials
    assert result.verdict in ("INCOMPLETE", "NOT EVALUABLE") and not result.passed


def test_left_hand_salute_is_caught():
    pose = front()
    # mirror the salute onto the left arm: left hand at the left eyebrow
    cx = 300.0
    for src, dst in (("right_elbow", "left_elbow"), ("right_wrist", "left_wrist")):
        x, y = front(salute=True).xy(src)
        pose.keypoints[pose._index[dst], :2] = (2 * cx - x, y)
    obs = [Observation(i / 15, "front", pose) for i in range(30)]
    [result] = evaluate(obs, Position.SALUTE)
    assert result.detected == Position.SALUTE
    statuses = {r.rule.id: r.status for r in result.rules}
    assert statuses["salute_right_hand"] == "fail" and not result.passed
