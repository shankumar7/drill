"""Pace-rate measurement on synthetic marching (known cadence)."""

import numpy as np
import pytest

from backend.drill.evaluator import Observation, evaluate
from backend.drill.rules import Position
from tests.test_drill_rules import profile

FPS = 30


def marching(cadence_per_min: float, seconds: float = 8.0, noise_px: float = 2.0, seed: int = 0):
    """Side view of a cadet marching across the frame at a known pace rate."""
    rng = np.random.default_rng(seed)
    base = profile()
    names = ("left_ankle", "right_ankle", "left_wrist", "right_wrist", "left_hip", "right_hip")
    idx = {n: base._index[n] for n in names}
    obs = [Observation(i / FPS, "side", base) for i in range(FPS)]  # stand still 1 s first
    stride_hz = cadence_per_min / 120.0  # one stride = two paces
    for i in range(int(seconds * FPS)):
        t = 1.0 + i / FPS
        phase = np.sin(2 * np.pi * stride_hz * (t - 1.0))
        p = profile()
        p.keypoints[:, 0] -= 60 * (t - 1.0)  # walking across the view (to image-left)
        p.keypoints[idx["left_ankle"], 0] -= 40 * phase
        p.keypoints[idx["right_ankle"], 0] += 40 * phase
        p.keypoints[idx["left_wrist"], 0] += 45 * phase
        p.keypoints[idx["right_wrist"], 0] -= 45 * phase
        p.keypoints[:, :2] += rng.normal(0, noise_px, (len(p.keypoints), 2))
        obs.append(Observation(t, "side", p))
    return obs


@pytest.mark.parametrize("cadence,movement", [(120, Position.TEJ_CHAAL), (135, Position.TEJ_CHAAL), (70, Position.DHIRE_CHAAL)])
def test_cadence_is_recovered(cadence, movement):
    [result] = evaluate(marching(cadence), movement, paces_per_min=cadence)
    rule = next(r for r in result.rules if r.rule.feature == "cadence_per_min")
    assert rule.status == "pass", rule.message
    assert abs(rule.value - cadence) <= 4


def test_wrong_pace_rate_is_advice_not_a_failure():
    [result] = evaluate(marching(100), Position.TEJ_CHAAL, paces_per_min=120)
    rule = next(r for r in result.rules if r.rule.feature == "cadence_per_min")
    assert rule.status == "marginal" and abs(rule.value - 100) <= 4


def test_quick_and_slow_march_are_told_apart_by_the_arms():
    def swinging(o):  # hands up to shoulder height every other pace
        k = o.pose.keypoints
        k[o.pose._index["left_wrist"], 1] -= max(0.0, np.sin(2 * np.pi * (o.t - 1))) * 150
        return o

    quick, slow = [swinging(o) for o in marching(120)], marching(70)
    assert evaluate(quick, Position.TEJ_CHAAL)[0].verdict == "PASS"
    assert evaluate(quick, Position.DHIRE_CHAAL)[0].verdict == "WRONG POSITION"
    assert evaluate(slow, Position.DHIRE_CHAAL)[0].verdict == "PASS"
    assert evaluate(slow, Position.TEJ_CHAAL)[0].verdict == "WRONG POSITION"


def test_irregular_movement_is_not_scored():
    rng = np.random.default_rng(1)
    obs = marching(120)
    moving = obs[FPS:]
    poses = [o.pose for o in moving]
    rng.shuffle(poses)  # same body positions, but in random order: no rhythm
    for o, pose in zip(moving, poses):
        o.pose = pose
    [result] = evaluate(obs, Position.TEJ_CHAAL)
    rule = next(r for r in result.rules if r.rule.feature == "cadence_per_min")
    assert rule.status == "not_evaluable"


def test_a_march_hidden_most_of_the_time_gets_no_verdict():
    full = marching(120)
    start, end = full[0].t, full[-1].t
    hidden = [o for o in full if o.t < start + 0.4 or o.t > end - 0.2]  # another cadet stood in between
    assert evaluate(full, Position.TEJ_CHAAL)
    assert evaluate(hidden, Position.TEJ_CHAAL) == []
