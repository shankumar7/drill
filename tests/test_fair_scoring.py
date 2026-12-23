"""Faults found on a correct cadet's video: quick salutes, hidden faces, a passer-by, unsure cameras."""

import numpy as np

from backend.drill.evaluator import evaluate, find_holds, judge_window, main_result
from backend.drill.features import Facing, facing
from backend.drill.rules import FEET_30, HEELS_TOGETHER, Position
from backend.drill.take import main_subject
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
