"""Coaching: turn a scored position into clear corrections that lead to perfect drill.

Two layers, so coaching is always available and never wrong about the facts:

1. **Drill cues (always on, instant, offline).** Every failed or marginal check is
   turned into one instruction from the précis-based cue table below, worst check
   first, with how far it is from the ideal. This needs no AI model.
2. **Local AI coach (optional).** A language model running on this PC (through
   Ollama, see ``backend.coach.local_model``) rewrites the same facts into a short,
   natural instructor's briefing, optionally in Hindi. It only sees the measured
   facts, never decides a score or verdict, and its answer is checked: an answer
   that mentions numbers that are not in the facts, or that drops corrections, is
   thrown away and the drill cues are shown instead.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

INF = float("inf")
STATUS_ORDER = {"fail": 0, "marginal": 1}

# rule id -> (cue when the value is too high, cue when it is too low).
# Written as words of command a cadet can act on at once; {side} is filled in.
CUES: dict[str, tuple[str, str]] = {
    "heels_together": ("Bring the heels together until they touch.", ""),
    "feet_30_degrees": (
        "Turn the toes in: the feet open to 30°, no wider.",
        "Open the toes out to 30°, heels kept together.",
    ),
    "left_knee_braced": ("", "Brace the left knee fully straight; pull the kneecap up."),
    "right_knee_braced": ("", "Brace the right knee fully straight; pull the kneecap up."),
    "left_arm_at_seam": ("Bring the left arm in: thumb along the trouser seam.", ""),
    "right_arm_at_seam": ("Bring the right arm in: thumb along the trouser seam.", ""),
    "left_arm_hanging": ("Let the left arm hang straight down, close to the body.", ""),
    "right_arm_hanging": ("Let the right arm hang straight down, close to the body.", ""),
    "body_upright": ("Stand tall: stomach in, chest up, body straight from heels to head.", ""),
    "no_side_lean": ("Stand square: weight equally on both feet, no lean to the side.", ""),
    "neck_to_collar": ("Press the neck back to the collar and lift the chin.", ""),
    "shoulders_level": ("Level the shoulders and draw them back.", ""),
    "heel_gap_12in": (
        "Heels too far apart: close them to 12 inches (30 cm).",
        "Carry the left foot out to 12 inches (30 cm) between the heels.",
    ),
    "toe_gap_18in": (
        "Toes too far apart: 18 inches (46 cm) between the toes.",
        "Open the feet so the toes are 18 inches (46 cm) apart.",
    ),
    "hands_behind_back": ("", "Take both hands fully behind the back."),
    "hands_clasped_behind": ("Clasp the hands at the small of the back: left hand below, right hand on top.", ""),
    "salute_right_hand": ("Salute with the right hand; the left arm stays down at the side.", ""),
    "salute_upper_arm_level": (
        "Lower the right elbow to shoulder height.",
        "Raise the right elbow to shoulder height, upper arm out to the side.",
    ),
    "salute_hand_at_eyebrow": ("Bring the forefinger to the right eyebrow.", ""),
    "salute_forearm_angle": (
        "Bend the elbow more: bring the hand in to the eyebrow.",
        "Open the elbow a little: forearm angled up to the head.",
    ),
}


@dataclass
class Correction:
    rule_id: str
    title: str
    status: str  # fail | marginal
    score: float
    value: float
    unit: str
    target: str
    ideal: float
    direction: str  # "high" or "low": which side of the target the cadet is
    cue: str
    instruction: str  # précis wording
    view: str


@dataclass
class Coaching:
    position: str
    verdict: str
    score: float | None
    summary: str
    steps: list[str]  # corrections in order of priority
    good: list[str]  # checks already perfect
    instructor_checks: list[str]  # cannot be judged by camera
    not_seen: list[str]  # no camera had a view
    source: str = "drill cues"  # or "AI coach (<model>)"
    note: str = ""  # why the AI answer was not used, etc.
    corrections: list[Correction] = field(default_factory=list)

    def as_text(self) -> str:
        lines = [self.summary]
        lines += [f"{i}. {s}" for i, s in enumerate(self.steps, 1)]
        if self.good:
            lines.append("Good: " + ", ".join(self.good) + ".")
        if self.instructor_checks:
            lines.append("Instructor to check: " + ", ".join(self.instructor_checks) + ".")
        if self.not_seen:
            lines.append("Not seen by any camera: " + ", ".join(self.not_seen) + ".")
        return "\n".join(lines)


def _fmt(value: float) -> str:
    return f"{value:.0f}"


def _with_unit(value: float, unit: str) -> str:
    return f"{value:.0f}{unit}" if unit == "°" else f"{value:.0f} {unit}".strip()


def corrections(result) -> list[Correction]:
    """Failed and marginal checks of a PositionResult, worst first."""
    out = []
    for r in result.rules:
        if r.status not in STATUS_ORDER or r.value is None:
            continue
        rule = r.rule
        direction = "high" if r.value > rule.high else "low" if r.value < rule.low else (
            "high" if r.value > rule.ideal_value else "low"
        )
        high_cue, low_cue = CUES.get(rule.id, ("", ""))
        cue = high_cue if direction == "high" else low_cue
        if not cue:  # rule without a cue (new rule, march checks): say it plainly
            where = "too much" if direction == "high" else "too little"
            cue = f"{rule.title}: {where} ({_with_unit(r.value, rule.unit)}, target {rule.target_text()})."
        out.append(
            Correction(
                rule.id, rule.title, r.status, float(r.score or 0.0), float(r.value), rule.unit,
                rule.target_text(), float(rule.ideal_value), direction, cue, rule.instruction, r.view or "",
            )
        )  # fmt: skip
    out.sort(key=lambda c: (STATUS_ORDER[c.status], c.score))
    return out


def rule_coaching(result) -> Coaching:
    """Coaching from the drill cue table alone (no AI)."""
    fixes = corrections(result)
    good = [r.rule.title for r in result.rules if r.status == "pass"]
    instructor = [r.rule.title for r in result.rules if r.status == "not_measurable"]
    not_seen = [r.rule.title for r in result.rules if r.status == "not_evaluable"]
    verdict = result.verdict
    if verdict == "WRONG POSITION" and result.detected is not None:
        from backend.drill.rules import POSITION_TITLES

        summary = f"Wrong position: the cadet held {POSITION_TITLES[result.detected]} instead of {result.title}."
    elif verdict == "NOT EVALUABLE":
        summary = "No camera saw this position clearly enough to coach it."
    elif not fixes:
        summary = "Perfect on every check the cameras could see. Hold it exactly like this."
    else:
        n = len(fixes)
        summary = f"{n} correction{'s' if n != 1 else ''} to reach a perfect {result.title}, most important first."
    steps = []
    for c in fixes:
        detail = f"(measured {_with_unit(c.value, c.unit)}, target {c.target.replace(' °', '°')})"
        steps.append(f"{c.cue} {detail}")
    return Coaching(
        result.title, verdict, result.score, summary, steps, good, instructor, not_seen, corrections=fixes,
    )  # fmt: skip


# ------------------------------------------------------------------- AI coach

SYSTEM_PROMPT = """You are an experienced drill instructor (Indian Army / NCC) coaching one cadet towards a perfect {position}.
You receive facts measured by cameras. Rules:
- Use ONLY these facts. Never invent a check, a measurement or a number.
- Never change, question or recompute the score or the verdict.
- One correction per item in "corrections", in the same order, as a short word-of-command style instruction the cadet can act on immediately. You may use the cue and the précis wording; you may quote the measured and target values exactly as given.
- "summary": one or two sentences: the overall picture and the single most important fix.
- "encouragement": one short line naming what was already correct (from "correct"), or empty.
- Plain, simple {language}. No markdown."""


def facts(result, rule_based: Coaching) -> dict:
    """The only information the AI coach is given."""
    return {
        "position": result.title,
        "verdict": result.verdict,
        "score": None if result.score is None else round(result.score),
        "corrections": [
            {
                "check": c.title,
                "status": c.status,
                "measured": _with_unit(c.value, c.unit),
                "target": c.target,
                "too": "much" if c.direction == "high" else "little",
                "cue": c.cue,
                "precis": c.instruction,
            }
            for c in rule_based.corrections
        ],
        "correct": rule_based.good,
        "instructor_to_check": rule_based.instructor_checks,
        "not_seen_by_cameras": rule_based.not_seen,
    }


RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "corrections": {"type": "array", "items": {"type": "string"}},
        "encouragement": {"type": "string"},
    },
    "required": ["summary", "corrections", "encouragement"],
}

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _allowed_numbers(fact_sheet: dict) -> set[float]:
    text = json.dumps(fact_sheet, ensure_ascii=False)
    allowed = {float(x) for x in _NUMBER.findall(text)}
    allowed |= {float(i) for i in range(0, 11)}  # counting, "1." numbering
    return allowed


def check_answer(answer: dict, fact_sheet: dict) -> str:
    """Why an AI answer must be rejected ("" = it is fine)."""
    if not isinstance(answer, dict):
        return "not a JSON object"
    summary, steps, extra = answer.get("summary"), answer.get("corrections"), answer.get("encouragement", "")
    if not isinstance(summary, str) or not summary.strip():
        return "no summary"
    if not isinstance(steps, list) or not all(isinstance(s, str) and s.strip() for s in steps):
        return "corrections are not a list of sentences"
    if len(steps) != len(fact_sheet["corrections"]):
        return f"gave {len(steps)} corrections for {len(fact_sheet['corrections'])} faults"
    allowed = _allowed_numbers(fact_sheet)
    for text in [summary, extra, *steps]:
        for n in _NUMBER.findall(str(text)):
            if not any(abs(float(n) - a) < 0.6 for a in allowed):
                return f"mentioned a number ({n}) that was not measured"
    return ""


def ai_coaching(result, model, language: str = "English") -> Coaching:
    """Coaching phrased by the local model; falls back to the drill cues on any problem."""
    base = rule_coaching(result)
    if result.verdict == "NOT EVALUABLE":
        return base
    fact_sheet = facts(result, base)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(position=result.title, language=language)},
        {"role": "user", "content": json.dumps(fact_sheet, ensure_ascii=False, indent=1)},
    ]
    try:
        answer = model.chat_json(messages, RESPONSE_SCHEMA)
    except Exception as exc:  # noqa: BLE001 - model offline, timeout, bad JSON
        base.note = f"AI coach unavailable ({exc}); showing drill cues."
        return base
    problem = check_answer(answer, fact_sheet)
    if problem:
        base.note = f"AI answer rejected ({problem}); showing drill cues."
        return base
    good = [answer["encouragement"].strip()] if answer.get("encouragement", "").strip() else []
    return Coaching(
        base.position, base.verdict, base.score, answer["summary"].strip(),
        [s.strip() for s in answer["corrections"]], good, base.instructor_checks, base.not_seen,
        source=f"AI coach ({model.name})", corrections=base.corrections,
    )  # fmt: skip


def to_dict(coaching: Coaching) -> dict:
    return asdict(coaching)
