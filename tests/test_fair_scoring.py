"""Faults found on a correct cadet's video: quick salutes, hidden faces, a passer-by, unsure cameras."""

import numpy as np

from backend.drill.evaluator import evaluate, find_holds, judge_window, main_result
from backend.drill.features import Facing, facing
from backend.drill.rules import FEET_30, HEELS_TOGETHER, RULES, Position
from backend.drill.take import _match_cost, cut_off, main_subject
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
