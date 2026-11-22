"""Quick march (Tej Chaal) and slow march (Dhire Chaal).

Précis LO 1.1.4: quick march is a 30-inch pace at 120 paces a minute for
units/regiments (rifle units 140, NCC boys 116, NCC girls 110, recruits begin
at 135); the arm swings forward to shoulder height ("dahina baju aage kandhe ki
line mein") and fully back. Slow march is a 30-inch pace at 70 a minute.

Cadence: the difference between the two ankles (horizontal in a side view,
vertical in a front/back view) swings once per stride, i.e. every two paces.
Its period is found by autocorrelation, per camera; the most periodic camera
wins. This works whether the cadet marches across the view or straight at it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

import numpy as np

from backend.drill.evaluator import Hold, Observation, PositionResult, RuleResult, find_holds
from backend.drill.features import DEFAULT_HEIGHT_CM, Facing, facing
from backend.drill.rules import Position, Rule

SAMPLE_HZ = 30.0
MIN_SEGMENT_S = 2.0
# Only report a pace rate when the rhythm is clearly periodic over enough time;
# otherwise "not evaluable" (hand-held, panning or partly counted footage).
MIN_PERIODICITY = 0.6
MIN_SIGNAL_S = 4.0

PACE_RATES = {"Unit / regiment (120)": 120, "Recruits (135)": 135, "Rifle units (140)": 140, "NCC boys (116)": 116, "NCC girls (110)": 110}

CADENCE = Rule(
    "cadence", "Pace rate", "kadam ki raftar ek minute mein 120 kadam", "LO 1.1.4 para 3",
    "cadence_per_min", low=115, high=125, tolerance=10, unit="/min",
)  # fmt: skip
CADENCE_SLOW = Rule(
    "cadence_slow", "Pace rate", "kadam ki raftar 1-minute mein 70 kadam", "LO 1.1.4 para 11",
    "cadence_per_min", low=66, high=74, tolerance=8, unit="/min",
)  # fmt: skip
PACE_LENGTH = Rule(
    "pace_length", "Pace length 30 inches", "kadam ki lambai 30-inch", "LO 1.1.4 para 3",
    "pace_length_cm", low=70, high=83, tolerance=12, unit="cm", views=(Facing.PROFILE,),
)  # fmt: skip
ARM_SWING = Rule(
    "arm_swing_forward", "Arm swings forward to shoulder height", "dahina baju aage kandhe ki line mein",
    "LO 1.1.4 para 6", "arm_swing_forward_deg", low=70, high=110, tolerance=25, unit="°", views=(Facing.PROFILE,),
)  # fmt: skip
SLOW_ARMS = Rule(
    "arms_still_slow_march", "Arms steady at the sides", "baki position savdhan", "LO 1.1.4 para 14",
    "arm_swing_forward_deg", high=30, tolerance=20, unit="°", views=(Facing.PROFILE,),
)  # fmt: skip


def cadence_rule(paces_per_min: float) -> Rule:
    return replace(
        CADENCE,
        low=paces_per_min - 5,
        high=paces_per_min + 5,
        instruction=f"kadam ki raftar ek minute mein {paces_per_min:g} kadam",
    )


def marching_segments(observations: list[Observation], min_s: float = MIN_SEGMENT_S) -> list[Hold]:
    """Stretches between holds (the cadet is moving) of at least ``min_s``."""
    if not observations:
        return []
    t0, t1 = observations[0].t, observations[-1].t
    holds = find_holds(observations)
    edges = [t0] + [x for h in holds for x in (h.start, h.end)] + [t1]
    out = []
    for start, end in zip(edges[::2], edges[1::2]):
        if end - start >= min_s:
            out.append(Hold(start, end, [o for o in observations if start <= o.t <= end]))
    return out


def _pair_diff(p, a: str, b: str, axis: int) -> float | None:
    if not p.has(a, b) or p.height_px <= 0:
        return None
    return float((p.xy(a)[axis] - p.xy(b)[axis]) / p.height_px)


def _signal(obs: list[Observation], max_gap_s: float = 0.3) -> tuple[np.ndarray, Facing] | None:
    """Pace-rhythm signal resampled at SAMPLE_HZ, and the dominant facing.

    Sum of the normalised left-right differences of the ankles and of the
    wrists (arms swing in time with the paces and are easier to see than
    blurred feet). Horizontal differences in a side view, vertical otherwise.
    Only the longest stretch without gaps (cadet out of view) is used.
    """
    rows = []
    for o in obs:
        f = facing(o.pose)
        axis = 0 if f == Facing.PROFILE else 1
        ankle = _pair_diff(o.pose, "left_ankle", "right_ankle", axis)
        wrist = _pair_diff(o.pose, "left_wrist", "right_wrist", axis)
        if ankle is not None or wrist is not None:
            rows.append((o.t, ankle, wrist, f))
    if len(rows) < 20:
        return None
    # longest run without gaps
    runs, current = [], [rows[0]]
    for prev, row in zip(rows, rows[1:]):
        if row[0] - prev[0] > max_gap_s:
            runs.append(current)
            current = []
        current.append(row)
    runs.append(current)
    rows = max(runs, key=lambda r: r[-1][0] - r[0][0])
    if len(rows) < 20:
        return None
    t = np.array([r[0] for r in rows])
    grid = np.arange(t[0], t[-1], 1.0 / SAMPLE_HZ)
    total = np.zeros(len(grid))
    for col in (1, 2):
        pts = [(r[0], r[col]) for r in rows if r[col] is not None]
        if len(pts) < 15:
            continue
        tt, xx = map(np.array, zip(*pts))
        part = np.interp(grid, tt, xx)
        part = part - part.mean()
        std = part.std()
        if std > 0:
            # ankles and wrists swing in opposite phase (left foot with right arm)
            total += (part / std) * (1 if col == 1 else -1)
    total = np.convolve(total, np.ones(3) / 3, mode="same")
    faces = [r[3] for r in rows]
    return total, max(set(faces), key=faces.count)


def _stride_period(s: np.ndarray, min_s: float = 0.7, max_s: float = 2.2) -> tuple[float, float] | None:
    """(period in seconds, periodicity 0..1) of the strongest repetition."""
    n = len(s)
    lo, hi = int(min_s * SAMPLE_HZ), min(int(max_s * SAMPLE_HZ), n - 5)
    if hi <= lo or np.allclose(s, 0):
        return None
    ac = np.array([np.dot(s[:-k], s[k:]) / (np.linalg.norm(s[:-k]) * np.linalg.norm(s[k:]) + 1e-12) for k in range(1, hi + 1)])
    window = ac[lo - 1 : hi]
    # first clear peak (local maximum), so a 2-stride multiple is not chosen
    peaks = [i for i in range(1, len(window) - 1) if window[i] >= window[i - 1] and window[i] >= window[i + 1] and window[i] > 0.2]
    if not peaks:
        return None
    best = max(peaks, key=lambda i: window[i])
    first = next(i for i in peaks if window[i] >= 0.8 * window[best])
    return (lo + first) / SAMPLE_HZ, float(window[first])


def march_features(segment: Hold, height_cm: float = DEFAULT_HEIGHT_CM) -> dict[str, dict[Facing, list[float]]]:
    values: dict[str, dict[Facing, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_view: dict[str, list[Observation]] = defaultdict(list)
    for o in segment.observations:
        by_view[o.view].append(o)
    best: tuple[float, float, Facing] | None = None  # periodicity, cadence, facing
    for obs in by_view.values():
        sig = _signal(obs)
        if sig is None:
            continue
        period = _stride_period(sig[0])
        if period is None or period[1] < MIN_PERIODICITY or len(sig[0]) / SAMPLE_HZ < MIN_SIGNAL_S:
            continue
        cadence = 2 * 60.0 / period[0]
        if best is None or period[1] > best[0]:
            best = (period[1], cadence, sig[1])
        # pace length: a static side view the cadet crosses by more than a body height
        if sig[1] == Facing.PROFILE:
            pts = [(o.t, o.pose.mid("left_hip", "right_hip")[0], o.pose.height_px) for o in obs if o.pose.has("left_hip", "right_hip")]
            if len(pts) > 10:
                t, hx, h = map(np.array, zip(*pts))
                travel_px = abs(np.polyfit(t, hx, 1)[0]) * (t[-1] - t[0])
                if travel_px > np.median(h):
                    speed_cm_s = abs(np.polyfit(t, hx, 1)[0]) * height_cm / np.median(h)
                    values["pace_length_cm"][Facing.PROFILE].append(speed_cm_s / (cadence / 60.0))
        # arm swing, side view: how high the forward-swinging arm rises (0 = down, 90 = shoulder height)
        swings = []
        for o in obs:
            p = o.pose
            if facing(p) != Facing.PROFILE or not p.has("nose"):
                continue
            ahead = np.sign(p.xy("nose")[0] - p.mid("left_hip", "right_hip")[0]) if p.has("left_hip", "right_hip") else 0
            for side in ("left", "right"):
                s, w = f"{side}_shoulder", f"{side}_wrist"
                if ahead and p.has(s, w):
                    v = p.xy(w) - p.xy(s)
                    if np.sign(v[0]) == ahead:
                        swings.append(np.degrees(np.arctan2(abs(v[0]), v[1])))
        if len(swings) >= 6:
            values["arm_swing_forward_deg"][Facing.PROFILE].append(float(np.percentile(swings, 90)))
    if best is not None:
        for view in (Facing.FRONT, Facing.BACK, Facing.PROFILE):
            values["cadence_per_min"][view] = [best[1]] * 10 if view == best[2] else []
    return values


def evaluate_march(
    observations: list[Observation], movement: Position, height_cm: float = DEFAULT_HEIGHT_CM, paces_per_min: float = 120
) -> list[PositionResult]:
    if movement == Position.TEJ_CHAAL:
        rules = (cadence_rule(paces_per_min), PACE_LENGTH, ARM_SWING)
    else:
        rules = (CADENCE_SLOW, PACE_LENGTH, SLOW_ARMS)
    out = []
    for segment in marching_segments(observations):
        values = march_features(segment, height_cm)
        results = []
        for rule in rules:
            by_view = values.get(rule.feature, {})
            chosen = next((v for v in (Facing.PROFILE, Facing.FRONT, Facing.BACK) if by_view.get(v)), None)
            if chosen is None or (rule.views and chosen not in rule.views and rule.feature != "cadence_per_min"):
                results.append(RuleResult(rule, "not_evaluable", None, None, None))
                continue
            value = float(np.median(by_view[chosen]))
            score = rule.score(value)
            status = "pass" if score >= 100 else "marginal" if score >= 50 else "fail"
            results.append(RuleResult(rule, status, round(score, 1), value, chosen.value, len(by_view[chosen])))
        detected = movement if values.get("cadence_per_min") else None
        out.append(PositionResult(movement, segment, detected, results, commanded=movement))
    return out
