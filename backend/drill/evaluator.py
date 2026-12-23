"""Find held positions in a cadet's pose timeline and score them.

Input is a time-ordered list of observations (one pose of one cadet from one
camera at one moment). The evaluator

1. finds *holds*: stretches where the cadet is still for at least
   ``min_hold_s`` (positions are judged when held, not while moving into them);
2. recognises which position is being held (Savdhan, Vishram, Salute);
3. scores every rule of the expected position with the median of each feature
   over the hold, from the views that can see it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from backend.drill.features import DEFAULT_HEIGHT_CM, Facing, compute, facing, profile_foot_ratio
from backend.drill.rules import ESSENTIAL, POSITION_TITLES, RULES, Position, Rule
from backend.pose.skeleton import Pose

MIN_FRAMES_PER_RULE = 4


@dataclass
class Observation:
    t: float  # seconds, session clock
    view: str  # camera name
    pose: Pose


@dataclass
class RuleResult:
    rule: Rule
    status: str  # pass | marginal | fail | not_evaluable | not_measurable
    score: float | None
    value: float | None
    view: str | None  # camera the measurement came from
    frames: int = 0
    quality: float | None = None

    @property
    def message(self) -> str:
        if self.status == "not_measurable":
            return "Not measurable by camera; instructor to check."
        if self.status == "not_evaluable":
            return "No camera had a clear view of this."
        return f"Measured {self.value:.0f} {self.rule.unit} (target {self.rule.target_text()}) from the {self.view} camera."


@dataclass
class Hold:
    start: float
    end: float
    observations: list[Observation] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


PASS_MARK = 80.0
# A verdict needs at least this share of the camera-measurable checks to have
# been judged; otherwise a cadet could "pass" on the one or two checks a
# camera happened to see.
MIN_COVERAGE = 0.5
# After a turn he stands side on or with his back to a camera, which hides several checks.
MIN_COVERAGE_TURN = 0.3
HEAD_TURNED_CM = 5.0
HEAD_FRONT_CM = 2.5
# Ankles in correct drills: Savdhan 12-16 cm apart, Vishram 23-41 cm (five men).
VISHRAM_ANKLES_CM = 19.5
NARROW_VISHRAM_CM = 16.0  # between the two, hands behind the back tell it is Vishram
HANDS_AHEAD_CM = 5.0  # both wrists this far in front of the hips, seen side on, are not behind the back
SWAY_PER_S = 0.1  # body heights a second; a slower shift is too small to tell from a hand-held camera
MIN_OVERLAP_S = 0.3  # two cameras judge one position together only if they saw it at the same time


def compatible(commanded: Position | None, detected: Position | None) -> bool:
    """Did the cadet hold the commanded position? (Aaram Se looks like Vishram.)"""
    if commanded is None or detected is None or commanded == detected:
        return True
    return commanded == Position.AARAM_SE and detected == Position.VISHRAM


@dataclass
class PositionResult:
    position: Position  # the rules applied (the commanded position, if any)
    hold: Hold
    detected: Position | None  # what the cadet appeared to be doing
    rules: list[RuleResult]
    commanded: Position | None = None
    complete: bool = True  # False: a turn or halt that has not happened yet

    @property
    def title(self) -> str:
        return POSITION_TITLES[self.position]

    @property
    def score(self) -> float | None:
        scores = [r.score for r in self.rules if r.score is not None]
        return float(np.mean(scores)) if scores else None

    @property
    def coverage(self) -> float:
        """Share of camera-measurable checks that were actually judged."""
        judged = {r.rule.id for r in self.rules if r.score is not None}
        # e.g. hands behind the back: one of the three checks is enough, whichever camera saw it
        spare = {i for group in ESSENTIAL.get(self.position.value, ()) if judged & set(group) for i in set(group) - judged}
        if "feet_level" not in judged:
            spare.add("feet_level")  # an extra look at the feet from the front: not seeing it costs nothing
        measurable = [r for r in self.rules if r.status != "not_measurable" and r.rule.id not in spare]
        if not measurable:
            return 0.0
        return sum(r.score is not None for r in measurable) / len(measurable)

    @property
    def confidence(self) -> float:
        """Evidence quality, not an empirical probability of a correct verdict."""
        seen = [r.quality for r in self.rules if r.quality is not None]
        return self.coverage * (float(np.mean(seen)) if seen else 1.0)

    @property
    def missing_essentials(self) -> list[str]:
        """Essential checks (by id) that no camera could judge."""
        judged = {r.rule.id for r in self.rules if r.score is not None}
        return [group[0] for group in ESSENTIAL.get(self.position.value, ()) if not judged & set(group)]

    @property
    def wrong_position(self) -> bool:
        return not compatible(self.commanded, self.detected)

    @property
    def verdict(self) -> str:
        """PASS, NEEDS WORK, WRONG POSITION, INCOMPLETE or NOT EVALUABLE."""
        if self.score is None:
            return "NOT EVALUABLE"
        if self.wrong_position:
            return "WRONG POSITION"
        if any(r.status == "fail" for r in self.rules) or self.score < PASS_MARK:
            return "NEEDS WORK"
        from backend.drill.rules import TURN_ANGLES

        needed = MIN_COVERAGE_TURN if self.position in TURN_ANGLES else MIN_COVERAGE
        if self.coverage < needed or self.missing_essentials:
            return "INCOMPLETE"
        return "PASS"

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"


# --------------------------------------------------------------------------- holds


def _shift(a: Pose, b: Pose) -> np.ndarray | None:
    """The movement in pixels that the whole body shares (its median joint)."""
    if a.schema != b.schema:
        return None
    ok = (a.keypoints[:, 2] > 0.4) & (b.keypoints[:, 2] > 0.4)
    return np.median(a.keypoints[ok, :2] - b.keypoints[ok, :2], axis=0) if ok.sum() >= 5 else None


def _feet_shared(a: Pose, b: Pose, shift: np.ndarray) -> bool:
    """Did his feet move with the body in the picture? If they stood still he swayed; the camera did not shake."""
    if not (a.has("left_ankle", "right_ankle") and b.has("left_ankle", "right_ankle")):
        return False
    feet = a.mid("left_ankle", "right_ankle") - b.mid("left_ankle", "right_ankle")
    return bool(np.linalg.norm(feet - shift) <= 0.5 * np.linalg.norm(shift))


def _motion(a: Pose, b: Pose, shift: np.ndarray | None = None) -> float:
    """Keypoint movement between two poses, as a fraction of body height.

    The 85th percentile, not the median: a few joints are enough. One arm can still
    move unnoticed (4 of 26 joints), so find_holds also splits where a hand goes up or down.
    """
    if a.schema != b.schema:
        return float("inf")
    ok = (a.keypoints[:, 2] > 0.4) & (b.keypoints[:, 2] > 0.4)
    height = a.height_px
    if ok.sum() < 5 or height <= 0:
        return float("inf")
    # Linear percentile on at most 26 distances, without NumPy's general quantile dispatcher.
    delta = a.keypoints[ok, :2] - b.keypoints[ok, :2]
    if shift is not None:
        delta = delta - shift
    distances = np.sort(np.hypot(delta[:, 0], delta[:, 1]))
    rank = .85 * (len(distances) - 1)
    i = int(rank)
    return float((distances[i] + (rank-i) * (distances[i+1]-distances[i])) / height)


def _smoothed(obs: list[Observation], radius: int = 2) -> list[Pose]:
    """Each pose averaged with its neighbours (pose-model jitter is not movement)."""
    out = []
    kps = [o.pose.keypoints for o in obs]
    if kps and all(k.shape == kps[0].shape for k in kps):
        # Truncated edge windows. Confidence is the minimum over the same samples.
        a = np.stack(kps)
        indices = np.arange(len(obs))
        lo = np.maximum(indices-radius, 0)
        hi = np.minimum(indices+radius+1, len(obs))
        sums = np.pad(a[:, :, :2].cumsum(0), ((1, 0), (0, 0), (0, 0)))
        a[:, :, :2] = (sums[hi]-sums[lo]) / (hi-lo)[:, None, None]
        padded = np.pad(a[:, :, 2], ((radius, radius), (0, 0)), mode="edge")
        a[:, :, 2] = np.lib.stride_tricks.sliding_window_view(padded, 2*radius+1, axis=0).min(-1)
        return [Pose(k, o.pose.schema, o.pose.bbox, o.pose.score) for k, o in zip(a, obs)]
    for i, o in enumerate(obs):
        lo, hi = max(0, i - radius), min(len(obs), i + radius + 1)
        window = np.stack([k for k in kps[lo:hi] if k.shape == kps[i].shape])
        k = kps[i].copy()
        k[:, :2] = window[:, :, :2].mean(axis=0)
        k[:, 2] = window[:, :, 2].min(axis=0)
        out.append(Pose(k, o.pose.schema, o.pose.bbox, o.pose.score))
    return out


def _hand_up_bins(observations: list[Observation], bin_s: float) -> dict[int, bool]:
    """Is a hand above the shoulder, per time bin (majority of what the cameras saw)?"""
    votes: dict[int, list[bool]] = defaultdict(list)
    for o in observations:
        p = o.pose
        seen = [p.xy(f"{s}_wrist")[1] < p.xy(f"{s}_shoulder")[1] for s in ("left", "right") if p.has(f"{s}_wrist", f"{s}_shoulder")]
        if seen:
            votes[int(o.t / bin_s)].append(any(seen))
    raw = {k: sum(v) * 2 > len(v) for k, v in votes.items()}
    # one odd bin between two that agree is the pose model slipping, not a salute
    return {k: raw[k - 1] if k - 1 in raw and raw.get(k + 1) == raw[k - 1] else up for k, up in raw.items()}


def find_holds(
    observations: list[Observation],
    min_hold_s: float = 0.6,
    still_per_s: float = 0.08,
    span_s: float = 0.2,
    bin_s: float = 0.1,
) -> list[Hold]:
    """Stretches where the cadet is still.

    Movement is measured between poses ``span_s`` apart (comparing consecutive
    frames would mistake pose-model jitter for movement), as body-height
    fractions per second; breathing and sway are ~0.01-0.04. Time is split into
    ``bin_s`` bins; a bin is still when the median movement over all cameras
    seeing the cadet is below ``still_per_s``. One noisy camera cannot break a
    hold that the others see clearly. A shift of the whole body that does not
    lead anywhere within a second is the camera shaking, and is left out.
    """
    by_view: dict[str, list[Observation]] = defaultdict(list)
    for o in sorted(observations, key=lambda o: o.t):
        by_view[o.view].append(o)
    bins: dict[int, list[float]] = defaultdict(list)
    for obs in by_view.values():
        times = np.array([o.t for o in obs])
        smoothed = _smoothed(obs)
        for i, a in enumerate(obs):
            j = int(np.searchsorted(times, a.t + span_s))
            if j >= len(obs) or obs[j].t - a.t > 2 * span_s:
                continue
            rate = _motion(smoothed[i], smoothed[j]) / (obs[j].t - a.t)
            if still_per_s < rate < 5 * still_per_s:
                first = int(np.searchsorted(times, a.t + span_s / 2 - 0.5))
                last = int(np.searchsorted(times, a.t + span_s / 2 + 0.5, side="right")) - 1
                drift = _shift(smoothed[first], smoothed[last])
                lasted = max(times[last] - times[first], 0.5)
                if drift is not None and np.hypot(*drift) / lasted / a.pose.height_px <= still_per_s / 2:
                    shake = _shift(smoothed[i], smoothed[j])
                    speed = 0.0 if shake is None else float(np.hypot(*shake)) / (obs[j].t - a.t) / a.pose.height_px
                    if shake is not None and (speed <= SWAY_PER_S or _feet_shared(smoothed[i], smoothed[j], shake)):
                        rate = _motion(smoothed[i], smoothed[j], shake) / (obs[j].t - a.t)
            for k in range(int(a.t / bin_s), int(obs[j].t / bin_s) + 1):
                bins[k].append(rate)
    if not bins:
        return []
    still_bins = sorted(k for k, rates in bins.items() if np.median(rates) <= still_per_s)
    hand_up = _hand_up_bins(observations, bin_s)
    holds: list[Hold] = []
    run: list[int] = []
    for k in still_bins + [None]:
        same_hand = k is None or not run or hand_up.get(k, False) == hand_up.get(run[-1], False)
        if k is not None and run and k - run[-1] <= 2 and same_hand:  # tolerate a one-bin blip
            run.append(k)
            continue
        if run:
            start, end = run[0] * bin_s, (run[-1] + 1) * bin_s
            if end - start >= min_hold_s:
                holds.append(_seen_together(start, end, [o for o in observations if start <= o.t <= end]))
        run = [k] if k is not None else []
    return [h for h in holds if h.duration >= min_hold_s]


def _seen_together(start: float, end: float, observations: list[Observation]) -> Hold:
    """The hold, without cameras that did not see him at the same time as the one that saw most:
    two glimpses of different moments must not add up to one complete position."""
    spans: dict[str, list[float]] = defaultdict(list)
    for o in observations:
        spans[o.view].append(o.t)
    if len(spans) < 2:
        return Hold(start, end, observations)
    main = max(spans.values(), key=lambda t: max(t) - min(t))
    lo, hi = min(main), max(main)
    kept = {v for v, t in spans.items() if t is main or min(max(t), hi) - max(min(t), lo) >= MIN_OVERLAP_S}
    if len(kept) == len(spans):
        return Hold(start, end, observations)
    observations = [o for o in observations if o.view in kept]
    return Hold(max(start, min(o.t for o in observations)), min(end, max(o.t for o in observations)), observations)


# ------------------------------------------------------------------ recognition


class _Samples(list):
    """Values from one physical camera for a single feature and facing."""


def _medians(observations: list[Observation], height_cm: float) -> dict[str, dict[Facing, list[float]]]:
    values: dict[str, dict[Facing, list[float]]] = defaultdict(lambda: defaultdict(list))
    foot_ratio = profile_foot_ratio([o.pose for o in observations])  # the cadet's own foot length
    cameras = defaultdict(list)
    for o in observations:
        view = facing(o.pose)
        scores = np.clip(o.pose.keypoints[:, 2], 0, 1)
        quality = float(scores[:17].mean()) if np.isfinite(scores).all() else 0.0
        for name, value in compute(o.pose, height_cm, foot_ratio).items():
            weight = quality
            if name in ("heel_gap_cm", "toe_gap_cm", "feet_angle_deg") and len(scores) == 26:
                indices = {"heel_gap_cm": [24, 25], "toe_gap_cm": [20, 21], "feet_angle_deg": [20, 21, 24, 25]}
                weight = min(weight, float(min(scores[indices[name]])))
            cameras[name, view, o.view].append((value, weight))
    for (name, view, camera), pairs in cameras.items():
        if len(pairs) < MIN_FRAMES_PER_RULE:
            continue
        quality = float(np.mean([q for _, q in pairs]))
        if quality > getattr(values[name].get(view), "quality", 0):
            samples = _Samples(v for v, _ in pairs)
            samples.quality = quality
            samples.weights = [w for _, w in pairs]
            values[name][view] = samples
    return values


def _median_any(values, name: str) -> float | None:
    pooled = [v for vs in values.get(name, {}).values() for v in vs]
    return float(np.median(pooled)) if pooled else None


def recognise(values) -> Position | None:
    """Which position a hold looks like (Aaram Se looks like Vishram)."""
    # A salute with either hand is recognised as a salute; the "right hand"
    # check then fails a left-hand salute instead of it passing as Savdhan.
    for side in ("right", "left"):
        above = _median_any(values, f"{side}_wrist_above_shoulder_cm")
        if above is not None and above > 0:
            turn = _median_any(values, "head_turn_right_cm")
            if turn is not None and abs(turn) >= 5:
                return Position.SALUTE_RIGHT if turn > 0 else Position.SALUTE_LEFT
            return Position.SALUTE
    behind = _median_any(values, "wrists_behind_hip_cm")
    gap = _median_any(values, "ankle_gap_cm")
    if gap is not None and NARROW_VISHRAM_CM < gap <= VISHRAM_ANKLES_CM:
        clasped = _median_any(values, "hands_clasped_behind_cm")
        drawn_in = _median_any(values, "hands_behind_front_cm")
        if (behind is not None and behind >= 7) or (clasped is not None and clasped <= 22) or (drawn_in is not None and drawn_in >= 5):
            return Position.VISHRAM  # his feet are too close, but his hands are behind his back
    if gap is not None:
        return Position.VISHRAM if gap > VISHRAM_ANKLES_CM else Position.SAVDHAN
    # From the side alone, hands clearly behind mean Vishram; hands not seen behind prove nothing.
    return Position.VISHRAM if behind is not None and behind >= 7 else None


def _head_turn(observations: list[Observation], start: float, end: float, hold_start: float) -> tuple[float | None, bool]:
    """(strongest head turn held for a moment, was the arm seen going up?), towards his right (+).

    Once the hand is at the brow it hides part of the face and the pose model draws the
    face straight ahead; the turn is plain while the arm is still rising.
    """
    by_view: dict[str, list[tuple[float, float]]] = defaultdict(list)
    hanging: dict[str, set[float]] = defaultdict(set)
    square: dict[str, list[float]] = defaultdict(list)
    for o in observations:
        if not start <= o.t <= end:
            continue
        f = compute(o.pose)
        if (v := f.get("head_turn_right_cm")) is not None:
            by_view[o.view].append((o.t, v))
            p = o.pose
            square[o.view].append(abs(p.xy("left_shoulder")[0] - p.xy("right_shoulder")[0]) / max(p.height_px, 1.0))
            if f.get("right_wrist_above_shoulder_cm", 0.0) < -30:
                hanging[o.view].add(o.t)
    if not by_view:
        return None, False
    found = []  # (how squarely this camera sees him, strongest turn, was the arm seen going up)
    for view, pairs in by_view.items():
        best = None
        # A glance that was over before the salute began does not count: he looked to the front
        # again, for a moment, with the hand still at his side.
        for t, _ in reversed(pairs):
            near = [(u, v) for u, v in pairs if t - 0.25 <= u <= t]
            if t < hold_start and len(near) >= 4 and all(abs(v) <= HEAD_FRONT_CM and u in hanging[view] for u, v in near):
                pairs = [(u, v) for u, v in pairs if u >= t - 0.25]
                break
        rise = sum(t < hold_start for t, _ in pairs) >= 4
        for t, _ in pairs:
            near = [v for u, v in pairs if abs(u - t) <= 0.1]
            if len(near) >= 3 and (best is None or abs(np.median(near)) > abs(best)):
                best = float(np.median(near))
        if best is not None:
            found.append((float(np.median(square[view])), best, rise))
    # a camera that sees him at an angle shows the nose off to one side all the time
    return max(found, key=lambda f: f[0])[1:] if found else (None, False)


# ------------------------------------------------------------------- evaluation


def evaluate_hold(
    hold: Hold, position: Position, height_cm: float = DEFAULT_HEIGHT_CM, values=None
) -> PositionResult:
    values = values if values is not None else _medians(hold.observations, height_cm)
    results = []
    ahead = _median_any(values, "wrists_ahead_of_hip_cm")
    for rule in RULES[position]:
        if rule.feature == "hands_behind_front_cm" and ahead is not None and ahead >= HANDS_AHEAD_CM:
            # from the front, hands held in front of him look just like hands behind his back
            results.append(RuleResult(rule, "not_evaluable", None, None, None))
            continue
        if rule.feature in ("turn_deg", "march_s", "still_s"):
            continue  # measured over the whole movement, by turns.py
        if not rule.measurable:
            results.append(RuleResult(rule, "not_measurable", None, None, None))
            continue
        by_view = values.get(rule.feature, {})
        chosen = max((v for v in rule.views if len(by_view.get(v, [])) >= MIN_FRAMES_PER_RULE),
                     key=lambda v: getattr(by_view[v], "quality", 1), default=None)
        if chosen is None:
            results.append(RuleResult(rule, "not_evaluable", None, None, None))
            continue
        samples = by_view[chosen]
        if hasattr(samples, "weights") and max(samples.weights) != min(samples.weights):
            order = np.argsort(samples)
            cumulative = np.cumsum(np.array(samples.weights)[order])
            value = float(samples[order[np.searchsorted(cumulative, cumulative[-1] / 2)]])
        else:
            value = float(np.median(samples))
        if rule.one_way and rule.status(value) != "pass":
            results.append(RuleResult(rule, "not_evaluable", None, None, None))
            continue
        score = rule.score(value)
        status = rule.status(value)
        results.append(RuleResult(rule, status, round(score, 1), value, chosen.value, len(samples), getattr(samples, "quality", None)))
    return PositionResult(position, hold, recognise(values), results)


def evaluate(
    observations: list[Observation],
    expected: Position | None = None,
    height_cm: float = DEFAULT_HEIGHT_CM,
    paces_per_min: float = 120,
) -> list[PositionResult]:
    """Score every hold (or, for marches, every marching stretch).

    Without ``expected`` the recognised position is scored.
    """
    from backend.drill.rules import MOVEMENTS, SALUTES, TURN_ANGLES

    if expected in TURN_ANGLES or expected == Position.THAM:
        from backend.drill.turns import evaluate_halt, evaluate_turn

        if expected == Position.THAM:
            return evaluate_halt(observations, height_cm)
        return evaluate_turn(observations, expected, height_cm)

    if expected in MOVEMENTS:
        from backend.drill.march import evaluate_march

        return evaluate_march(observations, expected, height_cm, paces_per_min)
    out = []
    last_salute = float("-inf")
    for hold in find_holds(observations):
        values = _medians(hold.observations, height_cm)
        detected = recognise(values)
        if detected in SALUTES:
            turn, rise = _head_turn(observations, max(last_salute, hold.start - 0.8), hold.end, hold.start)
            if turn is not None:
                clear = abs(turn) >= HEAD_TURNED_CM or (rise and abs(turn) <= HEAD_FRONT_CM)
                if not clear and expected != Position.SALUTE:
                    values.pop("head_turn_right_cm", None)  # too weak to say which way he looked
                else:
                    values["head_turn_right_cm"] = {Facing.FRONT: [turn] * MIN_FRAMES_PER_RULE}
                detected = recognise(values)
            last_salute = hold.end
        if detected == Position.SALUTE and expected in SALUTES and "head_turn_right_cm" not in values:
            detected = None  # no camera saw which way the head was: not a wrong position
        target = expected or detected
        if target is None:
            continue
        result = evaluate_hold(hold, target, height_cm, values)
        result.detected = detected
        result.commanded = expected
        out.append(result)
    return out


def main_result(results: list[PositionResult], expected: Position | None) -> PositionResult | None:
    """The hold to report for a commanded position.

    Prefer the longest hold in which the cadet was recognisably in the commanded
    position (Aaram Se is recognised as Vishram: same feet and hands). If the
    cadet never took that position, report the longest hold, whose ``detected``
    shows what they did instead.
    """
    if not results:
        return None
    matching = [r for r in results if expected is None or (r.detected is not None and compatible(expected, r.detected))]
    unclear = [r for r in results if r.detected is None]  # rather "not seen" than a stance before or after it
    return max(matching or unclear or results, key=lambda r: r.hold.duration)


def _hand_up(result: PositionResult) -> bool:
    return any(_hand_up_bins(result.hold.observations, 0.1).values())


def judge_window(observations: list, expected, height_cm: float, paces_per_min: float):
    """The result for a stretch of live footage. A plain function so it can run in another process:
    scoring is pure Python, and in a thread it would stall the camera threads for ~0.1 s each time."""
    from backend.drill.rules import SALUTES

    result = main_result(evaluate(observations, expected, height_cm, paces_per_min), expected)
    if result is not None and expected in SALUTES:
        if result.detected not in (*SALUTES, None) or not _hand_up(result):
            return None  # standing before or after the salute is not a wrong salute
        cut = result.hold.start - observations[0].t < 0.3
        if cut and result.missing_essentials:
            return None  # the start of this salute has already slid out of the window
    return result if result is None or result.complete else None  # still waiting for the turn or halt
