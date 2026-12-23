"""Drill positions and their rules, taken from the drill précis.

Each rule measures one feature from the views that can see it, compares the
median over a held position with a target range, and scores it:

* inside the target range        -> 100, "pass"
* within ``tolerance`` beyond it -> falls linearly to 0, "marginal" above 50
* further out                    -> 0, "fail"
* no suitable view / keypoints   -> "not_evaluable" (never a guess)

``ref`` cites the précis ("LO 1.1.1 para 17" = Drill Ki Jankari, Savdhan,
paragraph 17). Rules marked "standard practice" are not spelled out in the
précis we have and must be confirmed by the instructor.

Targets were set from the précis, then checked against the instructor's
demonstration footage (see docs/RULES.md for the measured values).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from backend.drill.features import Facing

INF = float("inf")


class Position(str, Enum):
    SAVDHAN = "savdhan"
    VISHRAM = "vishram"
    AARAM_SE = "aaram_se"
    SALUTE = "salute"
    SALUTE_RIGHT = "dayne_salute"
    SALUTE_LEFT = "bayne_salute"
    TEJ_CHAAL = "tej_chaal"
    DHIRE_CHAAL = "dhire_chaal"
    TURN_RIGHT = "dayne_mudh"
    TURN_LEFT = "bayne_mudh"
    ABOUT_TURN = "piche_mudh"
    THAM = "tham"


MOVEMENTS = (Position.TEJ_CHAAL, Position.DHIRE_CHAAL)
SALUTES = (Position.SALUTE, Position.SALUTE_RIGHT, Position.SALUTE_LEFT)
# degrees turned, positive to the cadet's right
TURN_ANGLES = {Position.TURN_RIGHT: 90, Position.TURN_LEFT: -90, Position.ABOUT_TURN: 180}
# happen once and end in a still position, so live mode keeps the first complete judgement
ONCE = (*TURN_ANGLES, Position.THAM)


POSITION_TITLES = {
    Position.SAVDHAN: "Savdhan (Attention)",
    Position.VISHRAM: "Vishram (Stand at ease)",
    Position.AARAM_SE: "Aaram Se (Stand easy)",
    Position.SALUTE: "Samne Salute (Salute to the front)",
    Position.SALUTE_RIGHT: "Dayne Salute (Salute to the right) – experimental",
    Position.SALUTE_LEFT: "Bayne Salute (Salute to the left) – experimental",
    Position.TEJ_CHAAL: "Tej Chaal (Quick march) – experimental",
    Position.DHIRE_CHAAL: "Dhire Chaal (Slow march) – experimental",
    Position.TURN_RIGHT: "Dayne Mudh (Right turn) – experimental",
    Position.TURN_LEFT: "Bayne Mudh (Left turn) – experimental",
    Position.ABOUT_TURN: "Piche Mudh (About turn) – experimental",
    Position.THAM: "Tham (Halt) – experimental",
}


EDGE_SCORE = 85.0  # score at the edge of a check's target range
DETAIL_SCORE = 80.0  # lowest score of a missed detail: advice, not a reason to fail the drill


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    instruction: str  # the précis wording
    ref: str
    feature: str  # key in features.compute(); "" = cannot be measured by camera
    low: float = -INF
    high: float = INF
    tolerance: float = 1.0
    unit: str = ""
    ideal: float | None = None  # value that scores 100; None = derived from low/high
    views: tuple[Facing, ...] = (Facing.FRONT, Facing.BACK, Facing.PROFILE)  # in order of preference

    # A detail the cameras measure only roughly (feet at 30°, a level shoulder). Missing it is
    # advice; it fails the drill only when out by more than this many tolerances. 0 = a defining check.
    detail: float = 0.0
    one_way: bool = False  # the camera can confirm this but not rule it out: a miss counts as "not seen"

    @property
    def measurable(self) -> bool:
        return bool(self.feature)

    @property
    def ideal_value(self) -> float:
        """The value that earns 100: the middle of a two-sided target, otherwise
        one tolerance inside the bound (never past zero for gaps and leans)."""
        if self.ideal is not None:
            return self.ideal
        if self.low != -INF and self.high != INF:
            return (self.low + self.high) / 2
        if self.high != INF:
            return max(0.0, self.high - self.tolerance) if self.high > 0 else self.high - self.tolerance
        return self.low + self.tolerance

    def _excess(self, value: float) -> float:
        return (self.low - value) if value < self.low else (value - self.high) if value > self.high else 0.0

    def status(self, value: float) -> str:
        """pass inside the target, marginal within half a tolerance of it, else fail."""
        excess = self._excess(value)
        return "pass" if excess == 0 else "marginal" if excess <= self.tolerance * max(0.5, self.detail) else "fail"

    def score(self, value: float) -> float:
        """Graded score: 100 at the ideal value, EDGE_SCORE at the edge of the
        target, falling linearly to 0 one tolerance outside it."""
        excess = self._excess(value)
        if excess > 0:
            graded = max(0.0, EDGE_SCORE * (1.0 - excess / self.tolerance))
            return max(graded, DETAIL_SCORE) if self.detail and self.status(value) == "marginal" else graded
        ideal = self.ideal_value
        if value == ideal:
            return 100.0
        if value > ideal:
            if self.high == INF or ideal >= self.high:  # beyond the ideal on an open side
                return 100.0
            frac = (value - ideal) / (self.high - ideal)
        else:
            if self.low == -INF or ideal <= self.low:
                return 100.0
            frac = (ideal - value) / (ideal - self.low)
        return 100.0 - (100.0 - EDGE_SCORE) * min(1.0, frac)

    def target_text(self) -> str:
        if self.low == -INF:
            return f"≤ {self.high:g} {self.unit}".strip()
        if self.high == INF:
            return f"≥ {self.low:g} {self.unit}".strip()
        return f"{self.low:g}–{self.high:g} {self.unit}".strip()


FB = (Facing.FRONT, Facing.BACK)
F = (Facing.FRONT,)
P = (Facing.PROFILE,)

# --- shared rule blocks ------------------------------------------------------------

HEELS_TOGETHER = Rule(
    "heels_together", "Heels together", "donon erhian mili hui", "LO 1.1.1 para 17",
    "heel_gap_cm", high=14, tolerance=8, unit="cm", views=FB,
)  # fmt: skip
# From the front a foot left forward or in the air shows as one ankle lower than the other
# (correct cadets: up to 4 cm, stopped in mid-step: 7-15 cm).
FEET_LEVEL = Rule(
    "feet_level", "Both feet on the ground, side by side", "donon erhian mili hui", "LO 1.1.1 para 17",
    "feet_level_cm", high=5, tolerance=3, unit="cm", views=FB,
)  # fmt: skip
FEET_30 = Rule(
    "feet_30_degrees", "Feet at 30°", "panjon ka angle 30 degree", "LO 1.1.1 para 17",
    "feet_angle_deg", low=20, high=40, tolerance=15, unit="°", views=F, detail=INF,
)  # fmt: skip
KNEES_BRACED = (
    Rule("left_knee_braced", "Left knee braced", "donon ghutne kase hue", "LO 1.1.1 para 17",
         "left_knee_angle", low=170, tolerance=12, unit="°", views=P, detail=1),
    Rule("right_knee_braced", "Right knee braced", "donon ghutne kase hue", "LO 1.1.1 para 17",
         "right_knee_angle", low=170, tolerance=12, unit="°", views=P, detail=1),
)  # fmt: skip
UPRIGHT = (
    Rule("body_upright", "Body upright, chest out", "pet andar, chhati uthi hui", "LO 1.1.1 para 17",
         "trunk_lean_deg", high=7, tolerance=8, unit="°", views=P, detail=1),
    Rule("no_side_lean", "No lean to either side", "baki position savdhan", "LO 1.1.1 para 17",
         "trunk_side_lean_deg", high=4, tolerance=6, unit="°", views=FB, detail=1),
    Rule("neck_to_collar", "Neck back to the collar, chin up", "gardan collar ke sath mili hui, chin upar",
         "LO 1.1.1 para 17", "head_forward_cm", high=6, tolerance=6, unit="cm", views=P, detail=2),
)  # fmt: skip
SHOULDERS_LEVEL = Rule(
    "shoulders_level", "Shoulders level and back", "kandhe pichhe khinche hue", "LO 1.1.1 para 17",
    "shoulder_tilt_deg", high=4, tolerance=6, unit="°", views=FB, detail=1,
)  # fmt: skip


def _arm_at_side(side: str) -> tuple[Rule, ...]:
    name = side.capitalize()
    return (
        Rule(f"{side}_arm_at_seam", f"{name} arm along the trouser seam", "baju pant ki silai ke sath mile hue",
             "LO 1.1.1 para 17", f"{side}_wrist_to_hip_lateral_cm", high=16, tolerance=10, unit="cm", views=FB),
        Rule(f"{side}_arm_hanging", f"{name} arm hanging straight down", "baju pant ki silai ke sath mile hue",
             "LO 1.1.1 para 17", f"{side}_upper_arm_elevation_deg", high=20, tolerance=15, unit="°", views=FB),
    )  # fmt: skip


NOT_MEASURABLE = (
    Rule("fists_closed", "Fists naturally closed", "mutthi kudrati taur par bandh", "LO 1.1.1 para 17", ""),
    Rule("eyes_front", "Eyes to the front", "nigah samne", "LO 1.1.1 para 17", ""),
)  # fmt: skip

VISHRAM_FEET = (
    Rule("heel_gap_12in", "Heels 12 inches apart", "erhi to erhi 12 inch", "LO 1.1.1 para 21",
         "heel_gap_cm", low=24, high=38, tolerance=10, unit="cm", views=FB, detail=0.8),
    Rule("toe_gap_18in", "Toes 18 inches apart", "panja to panja 18 inch", "LO 1.1.1 para 21",
         "toe_gap_cm", low=38, high=54, tolerance=12, unit="cm", views=F, detail=2),
)  # fmt: skip
HANDS_BEHIND = Rule(
    "hands_behind_back", "Both hands behind the back", "donon hath pichhe, bayen hath niche dahina upar",
    "LO 1.1.1 para 22", "wrists_behind_hip_cm", low=7, tolerance=6, unit="cm", views=P, one_way=True,
)  # fmt: skip
HANDS_CLASPED = Rule(
    "hands_clasped_behind", "Hands clasped at the small of the back", "bayen hath niche se dahina hath upar se pakren",
    "LO 1.1.1 para 21-22", "hands_clasped_behind_cm", high=22, tolerance=12, unit="cm", views=(Facing.BACK,), one_way=True,
)  # fmt: skip
# From the front the hands are hidden, but hands behind the back draw the wrists up and in.
HANDS_BEHIND_FRONT = Rule(
    "hands_behind_front", "Hands behind the back, not at the sides", "donon hath pichhe",
    "LO 1.1.1 para 22", "hands_behind_front_cm", low=5, tolerance=4, unit="cm", views=F,
)  # fmt: skip

# --- essential checks ------------------------------------------------------------------
# A verdict needs each group judged by at least one of its checks. Without them a
# cadet could pass on what one camera happened to see (e.g. arms only, feet unseen).
ESSENTIAL: dict[str, tuple[tuple[str, ...], ...]] = {
    "savdhan": (("heels_together",),),
    "vishram": (("heel_gap_12in",), ("hands_behind_back", "hands_clasped_behind", "hands_behind_front")),
    "aaram_se": (("heel_gap_12in",), ("hands_behind_back", "hands_clasped_behind", "hands_behind_front")),
    "salute": (("salute_hand_at_eyebrow",), ("salute_upper_arm_level",), ("head_to_front",)),
    "dayne_salute": (("salute_hand_at_eyebrow",), ("salute_upper_arm_level",), ("head_to_right",)),
    "bayne_salute": (("salute_hand_at_eyebrow",), ("salute_upper_arm_level",), ("head_to_left",)),
    "dayne_mudh": (("turn_right",), ("heels_together", "feet_together_side")),
    "bayne_mudh": (("turn_left",), ("heels_together", "feet_together_side")),
    "piche_mudh": (("turn_about",), ("heels_together", "feet_together_side")),
    "tham": (("halt_from_march",), ("heels_together", "feet_together_side")),
    "tej_chaal": (("paces",), ("arm_swing_forward",)),
    "dhire_chaal": (("paces",), ("arms_still_slow_march",)),
}

# --- positions -----------------------------------------------------------------------

RULES: dict[Position, tuple[Rule, ...]] = {
    Position.SAVDHAN: (
        HEELS_TOGETHER, FEET_LEVEL, FEET_30, *KNEES_BRACED, *_arm_at_side("left"), *_arm_at_side("right"),
        *UPRIGHT, SHOULDERS_LEVEL, *NOT_MEASURABLE,
    ),
    Position.VISHRAM: (
        *VISHRAM_FEET, *KNEES_BRACED, HANDS_BEHIND, HANDS_CLASPED, HANDS_BEHIND_FRONT, *UPRIGHT, SHOULDERS_LEVEL,
    ),
    # Aaram Se: upper body may relax, feet must not move (LO 1.1.1 para 22).
    Position.AARAM_SE: (
        *VISHRAM_FEET, HANDS_BEHIND, HANDS_CLASPED, HANDS_BEHIND_FRONT,
    ),
    Position.SALUTE: (
        Rule("salute_right_hand", "Salute with the right hand, left arm down", "standard practice",
             "standard practice (confirm with instructor)", "left_wrist_above_shoulder_cm",
             high=-20, tolerance=15, unit="cm", views=FB),  # side on, the pose model mixes up the arms
        Rule("salute_upper_arm_level", "Right upper arm level with the shoulder", "standard practice",
             "standard practice (confirm with instructor)", "right_upper_arm_elevation_deg",
             low=80, high=145, tolerance=20, unit="°", views=FB),
        Rule("salute_hand_at_eyebrow", "Hand at the right eyebrow", "standard practice",
             "standard practice (confirm with instructor)", "right_wrist_to_eye_cm",
             high=30, tolerance=12, unit="cm", views=FB),
        Rule("salute_forearm_angle", "Forearm angled up to the head", "standard practice",
             "standard practice (confirm with instructor)", "right_elbow_angle",
             low=35, high=80, tolerance=20, unit="°", views=FB, detail=1),
        *_arm_at_side("left"), HEELS_TOGETHER, *KNEES_BRACED, UPRIGHT[0], UPRIGHT[2],
    ),
}  # fmt: skip


_STANDARD = "standard practice (confirm with instructor)"


def _head(rule_id: str, title: str, low: float = -INF, high: float = INF) -> Rule:
    return Rule(rule_id, title, "standard practice", _STANDARD, "head_turn_right_cm",
                low=low, high=high, tolerance=4, unit="cm", views=FB)  # fmt: skip


# A salute to the side is the front salute with the head and eyes turned that way.
RULES[Position.SALUTE_RIGHT] = (*RULES[Position.SALUTE], _head("head_to_right", "Head and eyes turned to the right", low=5))
RULES[Position.SALUTE_LEFT] = (*RULES[Position.SALUTE], _head("head_to_left", "Head and eyes turned to the left", high=-5))
RULES[Position.SALUTE] = (*RULES[Position.SALUTE], _head("head_to_front", "Head and eyes to the front", low=-5, high=5))

# Turns and the halt: the movement first (measured in turns.py), then the Savdhan it ends in.
_FINISH = (HEELS_TOGETHER, FEET_LEVEL, *KNEES_BRACED, *_arm_at_side("left"), *_arm_at_side("right"), *UPRIGHT[:2], SHOULDERS_LEVEL)


# After a turn the front camera sees him side on: a foot not brought in is then left behind in the picture.
FEET_TOGETHER_SIDE = Rule(
    "feet_together_side", "Feet brought together", "erhian mili hui", _STANDARD,
    "feet_apart_side_cm", high=16, tolerance=10, unit="cm", views=P,
)  # fmt: skip


def _turn(rule_id: str, title: str, instruction: str, low: float, high: float) -> Rule:
    return Rule(rule_id, title, instruction, _STANDARD, "turn_deg", low=low, high=high, tolerance=30, unit="°")


RULES[Position.TURN_RIGHT] = (_turn("turn_right", "Turned 90° to the right", "dayne mud", 80, 100), FEET_TOGETHER_SIDE, *_FINISH)
RULES[Position.TURN_LEFT] = (_turn("turn_left", "Turned 90° to the left", "bayne mud", -100, -80), FEET_TOGETHER_SIDE, *_FINISH)
RULES[Position.ABOUT_TURN] = (_turn("turn_about", "Turned right round (180°)", "piche mud", 170, 190), FEET_TOGETHER_SIDE, *_FINISH)
RULES[Position.THAM] = (
    Rule("halt_from_march", "Halted from the march", "tham", _STANDARD, "march_s", low=0.5, tolerance=0.3, unit="s"),
    Rule("halt_steady", "Stayed still after the halt", "tham", _STANDARD, "still_s", low=1.0, tolerance=0.8, unit="s"),
    FEET_TOGETHER_SIDE, *_FINISH,
)  # fmt: skip
