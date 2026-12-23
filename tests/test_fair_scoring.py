"""Faults found on a correct cadet's video: quick salutes, hidden faces, a passer-by, unsure cameras."""

import numpy as np

from backend.drill.evaluator import Observation, evaluate, find_holds, judge_window, main_result
from backend.drill.features import Facing, facing
from backend.drill.rules import FEET_30, HEELS_TOGETHER, RULES, Position
from backend.drill.take import _match_cost, cut_off, main_subject, stalled_frames
from backend.pose.skeleton import Pose
from tests.test_drill_rules import CM, front, hold, profile, statuses
from tests.test_drills_12 import held, turned_away


def looking(pose: Pose, right_cm: float) -> Pose:
    pose.keypoints[pose._index["nose"], 0] -= right_cm * CM  # his right is the picture's left
    return pose


def salute(turn_rising: float, turn_held: float) -> list:
    """Savdhan, the arm going up, 1 s at the brow, and down again without a pause."""
    return (
        held(front(), 0, 1)
        + held(looking(front(), turn_rising), 1, 0.4)
        + held(looking(front(salute=True), turn_held), 1.4, 1)
        + held(front(), 2.4, 1)
    )


def test_a_quick_salute_is_not_mixed_with_the_savdhan_after_it():
    holds = find_holds(salute(0, 0))
    assert [round(h.start, 1) for h in holds][-1] >= 2.3
    result = main_result(evaluate(salute(0, 0), Position.SALUTE), Position.SALUTE)
    assert result.verdict == "PASS" and result.hold.end <= 2.5


def test_the_head_turn_is_read_while_the_arm_rises():
    for turn, right in ((10, Position.SALUTE_RIGHT), (-10, Position.SALUTE_LEFT)):
        obs = salute(turn, turn / 5)  # the hand then hides the face
        assert main_result(evaluate(obs, right), right).verdict == "PASS"
        for wrong in {Position.SALUTE, Position.SALUTE_RIGHT, Position.SALUTE_LEFT} - {right}:
            assert main_result(evaluate(obs, wrong), wrong).verdict == "WRONG POSITION"


def test_an_unclear_head_is_not_called_wrong_and_a_front_salute_is_not_a_side_salute():
    side = Position.SALUTE_RIGHT
    unclear = main_result(evaluate(salute(3.5, 3.5), side), side)
    assert unclear.verdict == "INCOMPLETE" and statuses(unclear)["head_to_right"] == "not_evaluable"
    assert main_result(evaluate(salute(0, 0), side), side).verdict == "WRONG POSITION"


def test_live_waits_for_the_salute_instead_of_calling_savdhan_wrong():
    assert judge_window(held(front(), 0, 3), Position.SALUTE, 172, 120) is None


def test_details_advise_but_defining_checks_fail():
    assert FEET_30.status(10) == "marginal" and FEET_30.score(0) >= 80
    assert HEELS_TOGETHER.status(35) == "fail"


def test_vishram_needs_the_hands_behind():
    behind = front(ankle_gap_cm=31, wrists_behind=True)
    for side in ("left", "right"):
        behind.keypoints[behind._index[f"{side}_wrist"], 1] -= 8 * CM
    assert evaluate(hold(behind, profile(hands_behind=True)), Position.VISHRAM)[0].verdict == "PASS"
    result = evaluate(held(front(ankle_gap_cm=31, arm_out_cm=14), 0, 2), Position.VISHRAM)[0]
    assert statuses(result)["hands_behind_front"] == "fail" and result.verdict == "NEEDS WORK"


def test_a_side_camera_alone_does_not_guess_savdhan():
    [result] = evaluate(held(profile(), 0, 2, "side"), Position.VISHRAM)
    assert result.verdict == "INCOMPLETE"


def test_a_turn_counts_from_the_way_he_first_faced():
    moving = []
    for i in range(20):  # never still before the turn
        p = front()
        p.keypoints[:, 0] += 12 * i
        moving += held(p, i / 20, 0.05)
    [result] = evaluate(moving + held(turned_away(front()), 1.5, 1), Position.ABOUT_TURN)
    assert result.rules[0].value == 180 and result.complete


def test_the_back_is_told_from_the_shoulders_not_the_face():
    assert facing(turned_away(front())) == Facing.BACK


def test_a_passer_by_does_not_replace_the_cadet():
    def person(x: float, height: float) -> Pose:
        return Pose(np.full((17, 3), 0.9), "coco17", np.array([x, 0.0, x + height / 3, height]), 0.9)

    frames = {i: [person(500, 500)] for i in range(300)}
    for i in range(400, 530):  # he comes back elsewhere while a smaller man crosses where he had stood
        frames[i] = [person(1200, 500), person(450 + i - 400, 380)]
    for i in range(530, 560):
        frames[i] = [person(580 + i - 530, 380)]
    subject = main_subject(frames)
    assert all(subject[i].bbox[3] == 500 for i in range(400, 530))
    assert not any(i in subject for i in range(530, 560))


def person_at(x0: float, y0: float, x1: float, y1: float) -> Pose:
    return Pose(np.full((17, 3), 0.9), "coco17", np.array([x0, y0, x1, y1], dtype=float), 0.9)


def test_the_cadet_is_not_swapped_for_someone_sitting_behind_him():
    sitting = person_at(336, 401, 386, 570)
    frames = {}
    for i in range(200):  # he walks right past the seated man, then out of the picture
        x = 900 - 6 * i
        frames[i] = [sitting] + ([person_at(x, 315, x + 110, 662)] if x > 0 else [])
    subject = main_subject(frames, 1920)
    assert all(p.bbox[3] == 662 for p in subject.values()) and len(subject) >= 140
    assert _match_cost(np.array([331.0, 315, 395, 664]), sitting) >= 1.0


def test_a_strip_of_a_person_at_the_edge_is_ignored():
    assert cut_off(person_at(-5, 392, 33, 576), 1920) and cut_off(person_at(1890, 300, 1922, 670), 1920)
    assert not cut_off(person_at(-3, 289, 161, 673), 1920) and not cut_off(person_at(76, 271, 159, 672), 1920)


def test_the_side_camera_does_not_call_a_salute_left_handed():
    side = profile()
    side.keypoints[side._index["left_wrist"], 1] = side.keypoints[side._index["nose"], 1]  # arms mixed up, side on
    result = evaluate(held(side, 0, 2, "side"), Position.SALUTE)[0]
    assert statuses(result)["salute_right_hand"] == "not_evaluable" and result.verdict == "INCOMPLETE"


def test_a_narrow_vishram_is_advice_but_a_very_narrow_one_fails():
    gap = next(r for r in RULES[Position.VISHRAM] if r.id == "heel_gap_12in")
    assert gap.status(17) == "marginal" and gap.status(12) == "fail"
    assert HEELS_TOGETHER.status(10) == "pass" and HEELS_TOGETHER.status(20) == "fail"


def test_a_camera_that_saw_him_late_does_not_outvote_the_one_that_saw_the_turn():
    obs = held(front(), 0, 1, "front") + held(turned_away(front()), 1.5, 1.5, "front")
    obs += held(front(), 1.2, 1.8, "side")  # this one could only tell his heading once he had turned
    [result] = evaluate(sorted(obs, key=lambda o: o.t), Position.ABOUT_TURN)
    assert result.rules[0].value == 180 and result.verdict != "WRONG POSITION"


def test_a_shaking_camera_does_not_hide_that_he_stands_still():
    obs = []
    for i in range(60):
        p = front()
        p.keypoints[:, 0] += 2 * CM * np.sin(i / 2)
        obs += held(p, i / 20, 0.05)
    assert max(h.duration for h in find_holds(obs)) >= 1.5


# ---------------------------------------------------------------- wrong passes


def moved(pose: Pose, joint: str, dx_cm: float = 0, dy_cm: float = 0) -> Pose:
    k = pose.keypoints.copy()
    k[pose._index[joint], :2] += (dx_cm * CM, dy_cm * CM)
    return Pose(k, pose.schema, pose.bbox, pose.score)


def walk(frames: int, change) -> list:
    return [Observation(i / 20, "front", change(i)) for i in range(frames)]


def stepping(i: int, one_foot: bool = False) -> Pose:
    foot = "left_ankle" if one_foot or i % 40 < 20 else "right_ankle"
    p = moved(front(), foot, dy_cm=-20 * abs(np.sin(np.pi * i / 20)))
    p.keypoints[:, 0] += 4 * i
    return p


def test_savdhan_with_a_foot_forward_or_raised_fails():
    for lower in (9, -30):
        [result] = evaluate(held(moved(front(), "left_ankle", dy_cm=lower), 0, 2), Position.SAVDHAN)
        assert statuses(result)["feet_level"] == "fail" and result.verdict == "NEEDS WORK"
    [good] = evaluate(held(moved(front(), "left_ankle", dy_cm=4), 0, 2), Position.SAVDHAN)
    assert good.verdict == "PASS"


def test_not_seeing_the_feet_from_the_front_costs_nothing():
    [result] = evaluate(held(profile(), 0, 2, "side"), Position.THAM) or [None]
    before = result.coverage
    result.rules = [r for r in result.rules if r.rule.id != "feet_level"]
    assert result.coverage == before


def test_walking_past_and_stopping_is_not_a_turn():
    obs = []
    for i in range(60):
        p = profile()
        p.keypoints[:, 0] -= 10 * i
        if i < 8:  # the first pace twists the shoulders: for a moment he seems to face elsewhere
            p.xy("left_shoulder")[0] -= 80
        obs.append(Observation(i / 20, "side", p))
    end = profile()
    end.keypoints[:, 0] -= 600
    for turn in (Position.TURN_LEFT, Position.TURN_RIGHT, Position.ABOUT_TURN):
        assert judge_window(obs + held(end, 3, 2, "side"), turn, 172, 120) is None


def test_turning_too_far_and_coming_back_fails():
    def at(degrees: float) -> Pose:
        p, a = front(), np.radians(degrees)
        for joint in ("shoulder", "hip"):
            for side in ("left", "right"):
                x = p.xy(f"{side}_{joint}")
                x[0] = 300 + (x[0] - 300) * np.cos(a)
        p.xy("nose")[0] = 300 - 12 * CM * np.sin(a)
        return p

    def turn(extra: float) -> list:
        angles = [270] * 20 + list(np.linspace(270, 360 + extra, 10)) + [360 + extra] * 10 + list(np.linspace(360 + extra, 360, 6)) + [360] * 40
        return [Observation(i / 20, "front", at(a)) for i, a in enumerate(angles)]

    assert main_result(evaluate(turn(0), Position.TURN_RIGHT), Position.TURN_RIGHT).verdict == "PASS"
    far = main_result(evaluate(turn(55), Position.TURN_RIGHT), Position.TURN_RIGHT)
    assert far.verdict == "NEEDS WORK" and far.rules[0].value > 120


def test_a_raised_foot_does_not_finish_a_turn():
    up = moved(moved(profile(), "left_ankle", dy_cm=-34), "left_knee", dy_cm=-34)
    assert judge_window(held(front(), 0, 1) + held(up, 1.4, 0.8), Position.TURN_RIGHT, 172, 120) is None


def test_swaying_on_fixed_feet_is_not_standing_still():
    def sway(i: int) -> Pose:
        p = front()
        p.keypoints[:15, 0] += 20 * np.sin(i * np.pi / 10)
        return p

    assert find_holds(walk(80, sway)) == []


def test_two_glimpses_at_different_moments_are_not_one_vishram():
    side = held(profile(hands_behind=True), 0, 0.8, "side")
    obs = side + held(front(ankle_gap_cm=31, wrists_behind=True), 0.8, 0.8)
    assert judge_window(obs, Position.VISHRAM, 172, 120).verdict == "INCOMPLETE"


def test_a_hand_held_up_is_not_a_swinging_arm():
    def hand_up(i: int) -> Pose:
        return moved(stepping(i), "right_wrist", dy_cm=-55)

    def swinging(i: int) -> Pose:
        return moved(stepping(i), "right_wrist", dy_cm=-55 * max(0.0, np.sin(np.pi * i / 20)))

    assert judge_window(walk(100, hand_up), Position.TEJ_CHAAL, 172, 120).verdict == "NEEDS WORK"
    assert judge_window(walk(100, swinging), Position.TEJ_CHAAL, 172, 120).verdict == "PASS"


def test_lifting_one_foot_again_and_again_is_not_a_march():
    end = front()
    end.keypoints[:, 0] += 400
    still = held(end, 5, 2)
    assert judge_window(walk(100, stepping) + still, Position.THAM, 172, 120).verdict == "PASS"
    assert judge_window(walk(100, lambda i: stepping(i, one_foot=True)) + still, Position.THAM, 172, 120) is None


def test_a_front_salute_needs_the_head_to_be_seen():
    p = front(salute=True)
    p.keypoints[p._index["nose"], 2] = 0
    [result] = evaluate(held(p, 0, 2), Position.SALUTE)
    assert result.verdict == "INCOMPLETE" and "salute_hand_at_eyebrow" not in result.missing_essentials


def test_a_glance_before_the_salute_does_not_change_it():
    obs = held(front(), 0, 0.4) + held(looking(front(), 10), 0.4, 0.35) + held(front(), 0.75, 0.45) + held(front(salute=True), 1.2, 1.5)
    assert judge_window(obs, Position.SALUTE, 172, 120).verdict == "PASS"
    assert judge_window(obs, Position.SALUTE_RIGHT, 172, 120).verdict == "WRONG POSITION"


def test_a_narrow_vishram_is_known_by_the_hands():
    [result] = evaluate(hold(front(ankle_gap_cm=17, wrists_behind=True), profile(hands_behind=True)), Position.VISHRAM)
    assert result.detected == Position.VISHRAM and result.verdict == "PASS"
    [still] = evaluate(hold(front(ankle_gap_cm=17), profile()), Position.SAVDHAN)
    assert still.detected == Position.SAVDHAN


def test_hands_seen_in_front_are_not_behind_the_back():
    ahead, side = front(ankle_gap_cm=31, wrists_behind=True), profile()
    for wrist in ("left_wrist", "right_wrist"):
        ahead, side = moved(ahead, wrist, dy_cm=-10), moved(side, wrist, -16, -10)
    [result] = evaluate(hold(ahead, side), Position.VISHRAM)
    assert result.verdict == "INCOMPLETE" and "hands_behind_back" in result.missing_essentials


def test_repeated_pictures_of_a_stalled_camera_are_not_scored(tmp_path):
    log = tmp_path / "front_frames.csv"
    log.write_text("frame,capture_time_s\n0,0.0\n1,0.0333\n2,0.9\n3,0.9333\n", encoding="utf-8")
    dropped = stalled_frames(log, 30, 29)
    assert set(range(2, 26)) <= dropped and not dropped & {0, 27, 28}
    assert stalled_frames(tmp_path / "none.csv", 30, 29) == set()
