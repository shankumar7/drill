"""The six drills added to the commanded positions: side salutes, turns and halt."""

import numpy as np
import pytest

from backend.drill.evaluator import Observation, evaluate, judge_window, main_result
from backend.drill.rules import MOVEMENTS, ONCE, POSITION_TITLES, RULES, Position
from backend.drill.turns import heading, stepping_s
from backend.pose.skeleton import HALPE26, Pose
from tests.test_drill_rules import front, profile

HEIGHT = 172.0


def turned_away(pose: Pose) -> Pose:
    """The same cadet seen from behind: left and right swap places in the picture."""
    k = pose.keypoints.copy()
    centre = (pose.bbox[0] + pose.bbox[2]) / 2
    k[:, 0] = 2 * centre - k[:, 0]
    return Pose(k, pose.schema, pose.bbox, pose.score)


def held(pose: Pose, start: float, seconds: float, view: str = "front") -> list[Observation]:
    return [Observation(start + i / 20, view, pose) for i in range(int(seconds * 20))]


def turn_to(before: Pose, after: Pose) -> list[Observation]:
    return held(before, 0, 1.5) + held(after, 2.5, 2.5)


def test_every_drill_on_the_list_has_rules_and_a_title():
    assert len(Position) == 12
    assert set(POSITION_TITLES) == set(Position)
    assert set(RULES) == set(Position) - set(MOVEMENTS)  # the marches build theirs from the pace setting


def test_heading_from_the_front_and_behind():
    assert heading(front()) == 0 and heading(turned_away(front())) == 180


@pytest.mark.parametrize("commanded", [Position.ABOUT_TURN])
def test_about_turn_passes_and_standing_still_does_not(commanded):
    [result] = evaluate(turn_to(front(), turned_away(front())), commanded, HEIGHT)
    assert result.rules[0].value == 180 and result.verdict == "PASS" and result.complete
    [still] = evaluate(held(front(), 0, 3), commanded, HEIGHT)
    assert still.verdict == "WRONG POSITION" and not still.complete
    assert judge_window(held(front(), 0, 3), commanded, HEIGHT, 120) is None, "live: keep waiting for the turn"


def test_turning_the_wrong_way_is_the_wrong_position():
    side = profile()
    result = main_result(evaluate(turn_to(front(), side), Position.ABOUT_TURN, HEIGHT), Position.ABOUT_TURN)
    assert result.verdict == "WRONG POSITION" and result.detected in (Position.TURN_LEFT, Position.TURN_RIGHT)


def test_one_stamped_foot_is_not_a_march():
    def lifted(name: str) -> Pose:
        p = front()
        k = p.keypoints.copy()
        k[p._index[name], 1] -= 0.3 * p.height_px
        return Pose(k, p.schema, p.bbox, p.score)

    one = held(lifted("left_ankle"), 0, 0.5) + held(front(), 0.5, 2)
    both = held(lifted("left_ankle"), 0, 0.5) + held(lifted("right_ankle"), 0.5, 0.5)
    assert stepping_s(one) == 0 and stepping_s(both) >= 0.9


def test_heading_when_he_stands_not_quite_side_on():
    def turned(across, nose):
        pose = front()
        middle = pose.mid("left_shoulder", "right_shoulder")
        torso = np.linalg.norm(middle - pose.mid("left_hip", "right_hip"))
        for name, x in (("left_shoulder", across / 2), ("right_shoulder", -across / 2), ("nose", nose)):
            pose.keypoints[HALPE26.index(name), 0] = middle[0] + x * torso
        return heading(pose)

    # a cadet filmed from a road's edge read 0.33 to 0.45 across the shoulders after a correct about turn
    assert turned(0.4, -0.23) == 90 and turned(-0.4, 0.33) == 270
    assert turned(0.4, -0.12) is None and turned(0.4, 0.0) is None  # half way round: still not known
    assert turned(0.1, -0.12) == 90


def test_the_halt_is_kept_in_live_mode_only_once_it_has_happened():
    assert Position.THAM in ONCE
    assert judge_window(held(front(), 0, 3), Position.THAM, HEIGHT, 120) is None
