"""Turns (mudh) and halt (tham): judged by what changes, not by one held position.

Which way the cadet faces each camera is read from the order of his shoulders
(seen from the front, his left shoulder is on the picture's right; from behind,
on its left) and, side on, from which way his nose points. The pose model is
just as sure of a face seen from behind, so face confidence cannot tell.

A turn is the heading he holds at the end minus the heading he held at the
start, followed by a check of the Savdhan he should finish in.
"""

from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np

from backend.drill.evaluator import Hold, Observation, PositionResult, RuleResult, evaluate_hold, find_holds
from backend.drill.features import DEFAULT_HEIGHT_CM
from backend.drill.march import paces_seen
from backend.drill.rules import RULES, TURN_ANGLES, Position
from backend.pose.skeleton import Pose

MIN_HALT_HOLD_S = 1.0
STEP_LIFT = 0.06  # ankle height difference, as a share of body height, that means a pace
# shorter than this, a turn may still be in progress (pivot, pause, bring the foot in)
MIN_FINAL_HOLD_S = 1.5
# but once both feet are together it is over
FEET_TOGETHER_CM = 16.0
MIN_HEADING_S = 0.3
# cadets go from one turn into the next with only a short stop
MIN_TURN_HOLD_S = 0.4
LATE_START_S = 0.5


def heading(p: Pose) -> int | None:
    """Degrees turned to the cadet's right from facing this camera: 0, 90, 180 or 270.
    None while he is at an angle in between, or cannot be seen well enough."""
    if not p.has("left_shoulder", "right_shoulder", "left_hip", "right_hip"):
        return None
    shoulders = p.mid("left_shoulder", "right_shoulder")
    torso = float(np.linalg.norm(shoulders - p.mid("left_hip", "right_hip")))
    if torso < 1:
        return None
    across = (p.xy("left_shoulder")[0] - p.xy("right_shoulder")[0]) / torso
    if abs(across) > 0.45:
        return 0 if across > 0 else 180
    if abs(across) > 0.3 or p.conf("nose") < 0.5:
        return None
    nose = (p.xy("nose")[0] - shoulders[0]) / torso
    if abs(nose) < 0.1:
        return None
    return 90 if nose < 0 else 270  # his own right is picture-left when he faces the camera


def _wrap(angle: int) -> int:
    """To (-180, 180]: positive is a turn to the right, and an about turn is +180."""
    angle %= 360
    return angle - 360 if angle > 180 else angle


def _common_heading(observations: list[Observation]) -> int | None:
    seen = Counter(h for h in (heading(o.pose) for o in observations) if h is not None)
    if not seen:
        return None
    value, count = seen.most_common(1)[0]
    return value if count >= 4 and count >= 0.6 * sum(seen.values()) else None


def _headings(observations: list[Observation]) -> list[tuple[float, float, int]]:
    """(start, end, heading) of every direction one camera saw him keep for a moment."""
    runs: list[list] = []
    for o in observations:
        h = heading(o.pose)
        if h is None:
            continue
        if runs and runs[-1][2] == h and o.t - runs[-1][1] <= 0.3:
            runs[-1][1] = o.t
            runs[-1][3] += 1
        else:
            runs.append([o.t, o.t, h, 1])
    return [(a, b, h) for a, b, h, n in runs if n >= 4 and b - a >= MIN_HEADING_S]


def turned(observations: list[Observation], last: Hold) -> tuple[int | None, int, str | None]:
    """(angle turned, cameras agreeing, one of their names): the direction he faced first
    against the direction of the final hold. The angle is None when no camera saw both
    ends, or the cameras do not agree."""
    by_view: dict[str, list[Observation]] = defaultdict(list)
    for o in observations:
        by_view[o.view].append(o)
    first = {view: h[0] for view, obs in by_view.items() if (h := _headings(obs))}
    began = min((h[0] for h in first.values()), default=0.0)
    angles = {}
    for view, before in first.items():
        if before[0] - began > LATE_START_S:
            continue  # by the time this camera could tell his heading he may already have turned
        after = _common_heading([o for o in by_view[view] if last.start <= o.t <= last.end])
        if after is not None:
            angles[view] = _wrap(after - before[2])
    if not angles:
        return None, 0, None
    value, count = Counter(angles.values()).most_common(1)[0]
    if count * 2 <= len(angles):
        return None, 0, None
    return value, count, next(v for v, a in angles.items() if a == value)


def _feet_together(hold: Hold, height_cm: float) -> bool:
    """Every camera that sees his ankles sees them together (not a pause in the pivot)."""
    gaps: dict[str, list[float]] = defaultdict(list)
    for o in hold.observations:
        p = o.pose
        if p.height_px > 0 and p.has("left_ankle", "right_ankle"):
            gaps[o.view].append(abs(p.xy("left_ankle")[0] - p.xy("right_ankle")[0]) * height_cm / p.height_px)
    return bool(gaps) and all(np.median(g) <= FEET_TOGETHER_CM for g in gaps.values())


def _result(position: Position, hold: Hold, height_cm: float, first_checks: list[RuleResult]) -> PositionResult:
    """``first_checks`` for the movement itself, then the finishing position."""
    final = evaluate_hold(hold, position, height_cm)
    done = {r.rule.id for r in first_checks}
    final.rules = first_checks + [r for r in final.rules if r.rule.id not in done]
    return final


def evaluate_turn(observations: list[Observation], position: Position, height_cm: float = DEFAULT_HEIGHT_CM) -> list[PositionResult]:
    holds = find_holds(observations, MIN_TURN_HOLD_S)
    if not holds:
        return []
    last = holds[-1]
    angle, frames, view = turned(observations, last)
    if angle == 0 and observations[-1].t - last.end > 1.0:
        angle = None  # he moved after that stance: the turn may be under way
    rule = RULES[position][0]
    if angle is None:
        check = RuleResult(rule, "not_evaluable", None, None, None)
    else:
        # -180 and 180 are the same about turn
        value = float(angle)
        check = RuleResult(rule, rule.status(value), round(rule.score(value), 1), value, view, frames)
    result = _result(position, last, height_cm, [check])
    made = next((p for p, a in TURN_ANGLES.items() if a == angle), None)
    result.detected = made or (Position.SAVDHAN if angle == 0 else None)
    result.commanded = position
    result.complete = made is not None and (
        last.duration >= MIN_FINAL_HOLD_S or _feet_together(last, height_cm)
    )
    return [result]


def stepping_s(observations: list[Observation]) -> float:
    """Seconds of marching: time with one foot well off the other's level, counted only
    when some camera saw each foot take a pace. One knee raised and stamped, as into
    Savdhan, is not marching; nor is the pose model losing him for a moment."""
    bins: set[int] = set()
    feet: dict[str, dict[bool, set[int]]] = defaultdict(lambda: defaultdict(set))  # view -> which foot up
    for o in observations:
        p = o.pose
        if p.height_px <= 0 or not p.has("left_ankle", "right_ankle"):
            continue
        lift = (p.xy("left_ankle")[1] - p.xy("right_ankle")[1]) / p.height_px
        if abs(lift) > STEP_LIFT:
            bins.add(int(o.t * 10))
            if heading(p) in (0, 180):  # side on, the pose model mixes up which leg is which
                feet[o.view][bool(lift > 0)].add(int(o.t * 10))
    both = any(len(up) == 2 and min(map(len, up.values())) >= 2 for up in feet.values())
    return len(bins) / 10 if both else 0.0


def marched_s(observations: list[Observation]) -> float:
    """Seconds of marching as the best camera saw it. The two steps of an about turn are not a march."""
    by_view: dict[str, list[Observation]] = defaultdict(list)
    for o in observations:
        by_view[o.view].append(o)
    best = 0.0
    for obs in by_view.values():
        paces = paces_seen(obs)
        if paces >= 3:
            best = max(best, stepping_s(obs))
        if paces >= 5:  # crossing the picture side on, where stepping_s cannot tell the feet apart
            best = max(best, paces * 0.5)
    return best


def evaluate_halt(observations: list[Observation], height_cm: float = DEFAULT_HEIGHT_CM) -> list[PositionResult]:
    holds = find_holds(observations)
    if not holds or not observations:
        return []
    last = holds[-1]
    moving = marched_s([o for o in observations if o.t < last.start])
    marched, halted = RULES[Position.THAM][:2]
    checks = [
        RuleResult(rule, rule.status(value), round(rule.score(value), 1), round(value, 1), last.observations[0].view)
        for rule, value in ((marched, moving), (halted, last.duration))
    ]
    result = _result(Position.THAM, last, height_cm, checks)
    result.detected = Position.THAM if moving >= marched.low else Position.SAVDHAN
    result.commanded = Position.THAM
    result.complete = moving >= marched.low and last.duration >= MIN_HALT_HOLD_S
    return [result]
