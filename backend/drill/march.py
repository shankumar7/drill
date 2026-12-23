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
from backend.drill.rules import INF, Position, Rule

SAMPLE_HZ = 30.0
MIN_SEGMENT_S = 2.0
MAX_GAP_S = 0.5
# Only report a pace rate when the rhythm is clearly periodic over enough time;
# otherwise "not evaluable" (hand-held, panning or partly counted footage).
MIN_PERIODICITY = 0.6
MIN_SIGNAL_S = 4.0

PACE_RATES = {"Unit / regiment (120)": 120, "Recruits (135)": 135, "Rifle units (140)": 140, "NCC boys (116)": 116, "NCC girls (110)": 110}

CADENCE = Rule(
    "cadence", "Pace rate", "kadam ki raftar ek minute mein 120 kadam", "LO 1.1.4 para 3",
    "cadence_per_min", low=115, high=125, tolerance=10, unit="/min", detail=INF,
)  # fmt: skip
CADENCE_SLOW = Rule(
    "cadence_slow", "Pace rate", "kadam ki raftar 1-minute mein 70 kadam", "LO 1.1.4 para 11",
    "cadence_per_min", low=66, high=74, tolerance=8, unit="/min", detail=INF,
)  # fmt: skip
PACE_LENGTH = Rule(
    "pace_length", "Pace length 30 inches", "kadam ki lambai 30-inch", "LO 1.1.4 para 3",
    "pace_length_cm", low=70, high=83, tolerance=12, unit="cm", views=(Facing.PROFILE,), detail=INF,
)  # fmt: skip
PACES = Rule(
    "paces", "Marching in clear paces", "kadam se kadam", "LO 1.1.4 para 3",
    "paces_seen", low=4, tolerance=2, unit="paces",
)  # fmt: skip
# Height of the swinging hand between hip (0) and shoulder (100), so any camera can judge it.
ARM_SWING = Rule(
    "arm_swing_forward", "Arm swings forward to shoulder height", "dahina baju aage kandhe ki line mein",
    "LO 1.1.4 para 6", "arm_swing_pct", low=60, tolerance=30, unit="%",
)  # fmt: skip
SLOW_ARMS = Rule(
    "arms_still_slow_march", "Arms steady at the sides", "baki position savdhan", "LO 1.1.4 para 14",
    "arm_lift_pct", high=35, tolerance=25, unit="%",
)  # fmt: skip


def cadence_rule(paces_per_min: float) -> Rule:
    return replace(
        CADENCE,
        low=paces_per_min - 5,
        high=paces_per_min + 5,
        instruction=f"kadam ki raftar ek minute mein {paces_per_min:g} kadam",
    )


def _seen_s(obs: list[Observation]) -> float:
    """Seconds the best camera really had him in view: a gap counts as unseen."""
    times: dict[str, list[float]] = {}
    for o in obs:
        times.setdefault(o.view, []).append(o.t)
    return max((sum(b - a for a, b in zip(ts, ts[1:]) if b - a <= MAX_GAP_S) for ts in times.values()), default=0.0)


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
            seen = [o for o in observations if start <= o.t <= end]
            if _seen_s(seen) >= 0.5 * (end - start):  # hidden for most of it: paces nobody saw are not missing paces
                out.append(Hold(start, end, seen))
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


def paces_seen(obs: list[Observation]) -> int:
    """Paces one camera saw: each time his feet part and close again."""
    count, apart = 0, False
    feet = {True: 0, False: 0}  # from in front: how often each foot was the higher one
    for o in obs:
        p = o.pose
        if p.height_px <= 0 or not p.has("left_ankle", "right_ankle"):
            continue
        axis = 0 if facing(p) == Facing.PROFILE else 1
        gap = abs(p.xy("left_ankle")[axis] - p.xy("right_ankle")[axis]) / p.height_px
        wide, close = (0.16, 0.09) if axis == 0 else (0.05, 0.025)
        if not apart and gap > wide:
            count, apart = count + 1, True
            if axis == 1:
                feet[bool(p.xy("left_ankle")[1] < p.xy("right_ankle")[1])] += 1
        elif apart and gap < close:
            apart = False
    # the same foot lifted again and again is not marching: feet take turns
    seen_from_front = sum(feet.values())
    return count - seen_from_front + min(seen_from_front, 2 * min(feet.values()) + 1)


def arm_lift(obs: list[Observation]) -> float | None:
    """How high the hands swing, in % of the way from hip to shoulder (90th percentile)."""
    lifts = []
    for o in obs:
        p = o.pose
        up = []
        for side in ("left", "right"):
            if p.has(f"{side}_shoulder", f"{side}_hip", f"{side}_wrist"):
                hip, shoulder = p.xy(f"{side}_hip")[1], p.xy(f"{side}_shoulder")[1]
                if hip - shoulder > 1:
                    up.append(100 * (hip - p.xy(f"{side}_wrist")[1]) / (hip - shoulder))
        if up:
            lifts.append(max(up))
    return float(np.percentile(lifts, 90)) if len(lifts) >= 10 else None


MIN_SWING_PCT = 20.0


def arm_swing(obs: list[Observation]) -> float | None:
    """Like arm_lift, but only for arms that go up and down: a hand held up is not a swinging arm."""
    sides: dict[str, list[float]] = defaultdict(list)
    for o in obs:
        p = o.pose
        for side in ("left", "right"):
            if p.has(f"{side}_shoulder", f"{side}_hip", f"{side}_wrist"):
                hip, shoulder = p.xy(f"{side}_hip")[1], p.xy(f"{side}_shoulder")[1]
                if hip - shoulder > 1:
                    sides[side].append(100 * (hip - p.xy(f"{side}_wrist")[1]) / (hip - shoulder))
    ranges = {s: float(np.subtract(*np.percentile(v, (95, 5)))) for s, v in sides.items() if len(v) >= 10}
    if not ranges:
        return None
    swinging = {s for s, r in ranges.items() if r >= MIN_SWING_PCT}
    if not swinging:
        return max(ranges.values())
    if swinging == set(sides):
        return arm_lift(obs)
    lifts = [v for s in swinging for v in sides[s]]
    return float(np.percentile(lifts, 90))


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
    seen = max(by_view.values(), key=paces_seen, default=[])
    lift = arm_lift(seen)
    if seen:
        view = max({facing(o.pose) for o in seen}, key=[facing(o.pose) for o in seen].count)
        values["paces_seen"][view] = [paces_seen(seen)]
        if lift is not None:
            values["arm_lift_pct"][view] = [lift]
        if (swing := arm_swing(seen)) is not None:
            values["arm_swing_pct"][view] = [swing]
    if best is not None:
        for view in (Facing.FRONT, Facing.BACK, Facing.PROFILE):
            values["cadence_per_min"][view] = [best[1]] * 10 if view == best[2] else []
    return values


def evaluate_march(
    observations: list[Observation], movement: Position, height_cm: float = DEFAULT_HEIGHT_CM, paces_per_min: float = 120
) -> list[PositionResult]:
    if movement == Position.TEJ_CHAAL:
        rules = (PACES, ARM_SWING, cadence_rule(paces_per_min), PACE_LENGTH)
    else:
        rules = (PACES, SLOW_ARMS, CADENCE_SLOW, PACE_LENGTH)
    out = []
    for segment in marching_segments(observations):
        values = march_features(segment, height_cm)
        results = []
        for rule in rules:
            by_view = values.get(rule.feature, {})
            chosen = next((v for v in (Facing.PROFILE, Facing.FRONT, Facing.BACK) if by_view.get(v)), None)
            if chosen is None or (rule.views and chosen not in rule.views ):
                results.append(RuleResult(rule, "not_evaluable", None, None, None))
                continue
            value = float(np.median(by_view[chosen]))
            score = rule.score(value)
            status = rule.status(value)
            results.append(RuleResult(rule, status, round(score, 1), value, chosen.value, len(by_view[chosen])))
        # quick or slow march: told apart by the arms, once he is seen marching
        first = lambda name: next((v[0] for v in values.get(name, {}).values() if v), None)  # noqa: E731
        lift, detected = first("arm_lift_pct"), None
        if lift is not None and (first("paces_seen") or 0) >= PACES.low:
            swing = first("arm_swing_pct")
            detected = Position.TEJ_CHAAL if swing is not None and swing >= 50 else Position.DHIRE_CHAAL if lift <= 40 else None
        out.append(PositionResult(movement, segment, detected, results, commanded=movement))
    return out
