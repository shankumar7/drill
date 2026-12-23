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

from backend.i18n import t_in
import json
import re
from dataclasses import asdict, dataclass, field

INF = float("inf")
STATUS_ORDER = {"fail": 0, "marginal": 1}

# rule id -> (cue when the value is too high, cue when it is too low).
# Written as words of command a cadet can act on at once; {side} is filled in.
CUES: dict[str, tuple[str, str]] = {
    "head_to_front": ("Head and eyes to the front.", ""),
    "head_to_right": ("Turn the head and eyes well to the right.", ""),
    "head_to_left": ("Turn the head and eyes well to the left.", ""),
    "turn_right": ("Turn fully to the right: a quarter turn, 90 degrees.", "Turn only a quarter turn to the right."),
    "turn_left": ("Turn only a quarter turn to the left.", "Turn fully to the left: a quarter turn, 90 degrees."),
    "turn_about": ("Turn right round to face the rear.", "Turn right round to face the rear."),
    "halt_from_march": ("Give the halt from the march, then stop.", ""),
    "halt_steady": ("Stand completely still after the halt.", ""),
    "cadence": ("Slow the pace to the standard rate.", "Quicken the pace to the standard rate."),
    "cadence_slow": ("Slow down: march at the slow-march rate.", "Quicken up to the slow-march rate."),
    "pace_length": ("Shorten the pace to 30 inches.", "Lengthen the pace to 30 inches."),
    "arm_swing_forward": ("Swing the arm no higher than shoulder level.", "Swing the arm forward up to shoulder level."),
    "paces": ("", "March in clear, regular paces."),
    "feet_level": ("Bring both feet together on the ground: no foot forward or raised.", ""),
    "feet_together_side": ("Bring the rear foot in: heels together after the turn.", ""),
    "hands_behind_front": ("", "Put both hands behind the back."),
    "arms_still_slow_march": ("Keep the arms steady at the sides.", ""),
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


# The same cues in Hindi (Devanagari) and Hinglish, using the précis's own drill words.
# Written by hand, not by the AI model: a 7B model's drill Hindi swapped left and right
# and used wrong words, so these tables are the only source for those languages.
# To be proofread once by an instructor.
CUES_HINDI: dict[str, tuple[str, str]] = {
    "head_to_front": ("सिर और निगाह सामने रखें।", ""),
    "head_to_right": ("सिर और निगाह पूरी तरह दाईं ओर घुमाएँ।", ""),
    "head_to_left": ("सिर और निगाह पूरी तरह बाईं ओर घुमाएँ।", ""),
    "turn_right": ("पूरा दाहिने मुड़ें: 90 डिग्री।", "दाहिने सिर्फ़ 90 डिग्री मुड़ें।"),
    "turn_left": ("बाएँ सिर्फ़ 90 डिग्री मुड़ें।", "पूरा बाएँ मुड़ें: 90 डिग्री।"),
    "turn_about": ("पूरा घूमकर पीछे की ओर मुँह करें।", "पूरा घूमकर पीछे की ओर मुँह करें।"),
    "halt_from_march": ("चाल से थम कर रुकें।", ""),
    "halt_steady": ("थमने के बाद बिल्कुल स्थिर रहें।", ""),
    "cadence": ("रफ़्तार धीमी करें, तय कदम प्रति मिनट पर चलें।", "रफ़्तार बढ़ाएँ, तय कदम प्रति मिनट पर चलें।"),
    "cadence_slow": ("धीरे चलें: धीरे चाल की रफ़्तार रखें।", "धीरे चाल की रफ़्तार तक बढ़ाएँ।"),
    "pace_length": ("कदम छोटा करें: 30 इंच।", "कदम लंबा करें: 30 इंच।"),
    "arm_swing_forward": ("बाज़ू कंधे से ऊपर न ले जाएँ।", "बाज़ू आगे कंधे की ऊँचाई तक लाएँ।"),
    "paces": ("", "साफ़ और बराबर कदम लें।"),
    "feet_level": ("दोनों पैर ज़मीन पर मिलाकर रखें: कोई पैर आगे या उठा हुआ न हो।", ""),
    "feet_together_side": ("मुड़ने के बाद पिछला पैर मिलाएँ: एड़ियाँ मिली हुई।", ""),
    "hands_behind_front": ("", "दोनों हाथ पीछे रखें।"),
    "arms_still_slow_march": ("बाज़ू बगल में स्थिर रखें।", ""),
    "heels_together": ("दोनों एड़ियाँ मिला लें, एड़ी से एड़ी छूनी चाहिए।", ""),
    "feet_30_degrees": ("पंजे अंदर लाएँ: पंजों का कोण 30 डिग्री, इससे अधिक नहीं।", "पंजे बाहर खोलें: पंजों का कोण 30 डिग्री, एड़ियाँ मिली हुई।"),
    "left_knee_braced": ("", "बायाँ घुटना कसकर सीधा रखें, घुटने की कटोरी ऊपर खींचें।"),
    "right_knee_braced": ("", "दायाँ घुटना कसकर सीधा रखें, घुटने की कटोरी ऊपर खींचें।"),
    "left_arm_at_seam": ("बायाँ बाजू अंदर लाएँ: अँगूठा पैंट की सिलाई के साथ।", ""),
    "right_arm_at_seam": ("दायाँ बाजू अंदर लाएँ: अँगूठा पैंट की सिलाई के साथ।", ""),
    "left_arm_hanging": ("बायाँ बाजू सीधा नीचे लटकाएँ, शरीर के साथ मिला हुआ।", ""),
    "right_arm_hanging": ("दायाँ बाजू सीधा नीचे लटकाएँ, शरीर के साथ मिला हुआ।", ""),
    "body_upright": ("सीधे खड़े रहें: पेट अंदर, छाती उठी हुई।", ""),
    "no_side_lean": ("बराबर खड़े रहें: वज़न दोनों पैरों पर, किसी तरफ़ झुकाव नहीं।", ""),
    "neck_to_collar": ("गर्दन कॉलर के साथ मिलाएँ, ठोड़ी ऊपर।", ""),
    "shoulders_level": ("कंधे बराबर रखें और पीछे खींचें।", ""),
    "heel_gap_12in": ("एड़ियाँ बहुत दूर हैं: एड़ी से एड़ी 12 इंच (30 सेमी)।", "बायाँ पैर बाहर ले जाएँ: एड़ी से एड़ी 12 इंच (30 सेमी)।"),
    "toe_gap_18in": ("पंजे बहुत दूर हैं: पंजे से पंजा 18 इंच (46 सेमी)।", "पैर खोलें: पंजे से पंजा 18 इंच (46 सेमी)।"),
    "hands_behind_back": ("", "दोनों हाथ पूरी तरह पीछे ले जाएँ।"),
    "hands_clasped_behind": ("हाथ कमर के निचले हिस्से पर पीछे पकड़ें: बायाँ हाथ नीचे, दायाँ हाथ ऊपर।", ""),
    "salute_right_hand": ("सलामी दाएँ हाथ से दें; बायाँ बाजू नीचे बगल में।", ""),
    "salute_upper_arm_level": ("दाईं कोहनी कंधे की ऊँचाई तक नीचे लाएँ।", "दाईं कोहनी कंधे की ऊँचाई तक ऊपर उठाएँ, बाजू बगल में बाहर।"),
    "salute_hand_at_eyebrow": ("तर्जनी उँगली दाईं भौंह पर लाएँ।", ""),
    "salute_forearm_angle": ("कोहनी और मोड़ें: हाथ भौंह के पास लाएँ।", "कोहनी थोड़ी खोलें: कलाई सिर की ओर तिरछी।"),
}
CUES_HINGLISH: dict[str, tuple[str, str]] = {
    "head_to_front": ("Sir aur nigah saamne rakho.", ""),
    "head_to_right": ("Sir aur nigah poori tarah daayein ghumao.", ""),
    "head_to_left": ("Sir aur nigah poori tarah baayein ghumao.", ""),
    "turn_right": ("Poora dahine mudo: 90 degree.", "Dahine sirf 90 degree mudo."),
    "turn_left": ("Baayein sirf 90 degree mudo.", "Poora baayein mudo: 90 degree."),
    "turn_about": ("Poora ghoomkar peeche ki taraf muh karo.", "Poora ghoomkar peeche ki taraf muh karo."),
    "halt_from_march": ("Chaal se tham kar ruko.", ""),
    "halt_steady": ("Thamne ke baad bilkul sthir raho.", ""),
    "cadence": ("Raftar dheemi karo, tay kadam per minute par chalo.", "Raftar badhao, tay kadam per minute par chalo."),
    "cadence_slow": ("Dheere chalo: dheere chal ki raftar rakho.", "Dheere chal ki raftar tak badhao."),
    "pace_length": ("Kadam chhota karo: 30 inch.", "Kadam lamba karo: 30 inch."),
    "arm_swing_forward": ("Baju kandhe se upar mat le jao.", "Baju aage kandhe ki unchai tak lao."),
    "paces": ("", "Saaf aur barabar kadam lo."),
    "feet_level": ("Dono pair zameen par milakar rakho: koi pair aage ya utha hua na ho.", ""),
    "feet_together_side": ("Mudne ke baad pichhla pair milao: erhiyan mili hui.", ""),
    "hands_behind_front": ("", "Dono hath peeche rakho."),
    "arms_still_slow_march": ("Baju bagal mein sthir rakho.", ""),
    "heels_together": ("Dono erhiyan mila lo, erhi se erhi chhuni chahiye.", ""),
    "feet_30_degrees": ("Panje andar lao: panjon ka angle 30 degree, isse zyada nahi.", "Panje bahar kholo: panjon ka angle 30 degree, erhiyan mili hui."),
    "left_knee_braced": ("", "Bayan ghutna kas ke seedha rakho, ghutne ki katori upar khincho."),
    "right_knee_braced": ("", "Dahina ghutna kas ke seedha rakho, ghutne ki katori upar khincho."),
    "left_arm_at_seam": ("Bayan baju andar lao: angutha pant ki silai ke sath.", ""),
    "right_arm_at_seam": ("Dahina baju andar lao: angutha pant ki silai ke sath.", ""),
    "left_arm_hanging": ("Bayan baju seedha neeche latkao, jism ke sath mila hua.", ""),
    "right_arm_hanging": ("Dahina baju seedha neeche latkao, jism ke sath mila hua.", ""),
    "body_upright": ("Seedhe khade raho: pet andar, chhati uthi hui.", ""),
    "no_side_lean": ("Barabar khade raho: wazan dono pairon par, kisi taraf jhukao nahi.", ""),
    "neck_to_collar": ("Gardan collar ke sath milao, chin upar.", ""),
    "shoulders_level": ("Kandhe barabar rakho aur pichhe khincho.", ""),
    "heel_gap_12in": ("Erhiyan bahut door hain: erhi se erhi 12 inch (30 cm).", "Bayan pair bahar le jao: erhi se erhi 12 inch (30 cm)."),
    "toe_gap_18in": ("Panje bahut door hain: panja se panja 18 inch (46 cm).", "Pair kholo: panja se panja 18 inch (46 cm)."),
    "hands_behind_back": ("", "Dono haath poori tarah pichhe le jao."),
    "hands_clasped_behind": ("Haath kamar ke neeche pichhe pakdo: bayan haath neeche, dahina haath upar.", ""),
    "salute_right_hand": ("Salute dahine haath se do; bayan baju neeche bagal mein.", ""),
    "salute_upper_arm_level": ("Dahini kohni kandhe ki unchai tak neeche lao.", "Dahini kohni kandhe ki unchai tak upar uthao, baju bagal mein bahar."),
    "salute_hand_at_eyebrow": ("Tarjani ungli dahini bhaun par lao.", ""),
    "salute_forearm_angle": ("Kohni aur modo: haath bhaun ke paas lao.", "Kohni thodi kholo: kalai sir ki taraf tirchhi."),
}
CUE_TABLES = {"English": CUES, "Hindi": CUES_HINDI, "Hinglish": CUES_HINGLISH}

# Fixed wording per language: (measured/target, summaries)
TEXT = {
    "English": {
        "detail": "(measured {value}, target {target})",
        "wrong": "Wrong position: the cadet held {detected} instead of {position}.",
        "unseen": "No camera saw this position clearly enough to coach it.",
        "perfect": "Perfect on every check the cameras could see. Hold it exactly like this.",
        "fixes": "{n} correction{s} to reach a perfect {position}, most important first.",
        "incomplete": "What the cameras saw is correct, but required checks were not seen. Show those clearly and repeat.",
    },
    "Hindi": {
        "detail": "(मापा {value}, लक्ष्य {target})",
        "wrong": "गलत पोज़ीशन: कैडेट ने {position} की जगह {detected} किया।",
        "unseen": "किसी कैमरे ने यह पोज़ीशन साफ़ नहीं देखी।",
        "perfect": "कैमरों से दिखी हर जाँच में बिल्कुल सही। ठीक ऐसे ही खड़े रहें।",
        "fixes": "सही {position} के लिए {n} सुधार, सबसे ज़रूरी पहले।",
        "incomplete": "कैमरों ने जो देखा वह सही है, पर ज़रूरी जाँच नहीं दिखी। साफ़ दिखाकर दोबारा करें।",
    },
    "Hinglish": {
        "detail": "(naapa {value}, target {target})",
        "wrong": "Galat position: cadet ne {position} ki jagah {detected} kiya.",
        "unseen": "Kisi camera ne yeh position saaf nahi dekhi.",
        "perfect": "Camera ne jo dekha, sab bilkul sahi. Bilkul aise hi khade raho.",
        "fixes": "Perfect {position} ke liye {n} sudhar, sabse zaroori pehle.",
        "incomplete": "Camera ne jo dekha woh sahi hai, par zaroori jaanch nahi dikhi. Saaf dikhakar dobara karo.",
    },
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
    language: str = "English"

    def as_text(self) -> str:
        lines = [self.summary]
        lines += [f"{i}. {s}" for i, s in enumerate(self.steps, 1)]
        if self.good:
            lines.append(t_in(self.language, "Good: ") + ", ".join(self.good) + ".")
        if self.instructor_checks:
            lines.append(t_in(self.language, "Instructor to check: ") + ", ".join(self.instructor_checks) + ".")
        if self.not_seen:
            lines.append(t_in(self.language, "Not seen by any camera: ") + ", ".join(self.not_seen) + ".")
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


def _cue(c: "Correction", language: str) -> str:
    table = CUE_TABLES.get(language, CUES)
    high, low = table.get(c.rule_id, ("", ""))
    return (high if c.direction == "high" else low) or c.cue  # no translation: English cue


def _detail(c: "Correction", language: str) -> str:
    target = c.target.replace(" °", "°")
    return TEXT.get(language, TEXT["English"])["detail"].format(value=_with_unit(c.value, c.unit), target=target)


def rule_coaching(result, language: str = "English") -> Coaching:
    """Coaching from the drill cue tables alone (no AI), in English, Hindi or Hinglish."""
    from backend.drill.rules import POSITION_TITLES

    text = TEXT.get(language, TEXT["English"])
    fixes = corrections(result)
    good = [t_in(language, r.rule.title) for r in result.rules if r.status == "pass"]
    instructor = [t_in(language, r.rule.title) for r in result.rules
                  if r.status == "not_measurable" or "confirm with instructor" in r.rule.ref]
    not_seen = [t_in(language, r.rule.title) for r in result.rules if r.status == "not_evaluable"]
    verdict = result.verdict
    if verdict == "WRONG POSITION" and result.detected is not None:
        summary = text["wrong"].format(detected=t_in(language, POSITION_TITLES[result.detected]), position=t_in(language, result.title))
    elif verdict == "NOT EVALUABLE":
        summary = text["unseen"]
    elif not fixes and verdict == "INCOMPLETE":
        summary = text["incomplete"]
    elif not fixes:
        summary = text["perfect"]
    else:
        n = len(fixes)
        summary = text["fixes"].format(n=n, s="s" if n != 1 else "", position=t_in(language, result.title))
    steps = [f"{_cue(c, language)} {_detail(c, language)}" for c in fixes]
    source = "drill cues" if language == "English" else f"drill cues ({language})"
    return Coaching(
        t_in(language, result.title), verdict, result.score, summary, steps, good, instructor, not_seen, source=source, corrections=fixes, language=language,
    )  # fmt: skip


# ------------------------------------------------------------------- AI coach

SYSTEM_PROMPT = """You are an experienced drill instructor (Indian Army / NCC) coaching one cadet towards a perfect {position}.
You receive the faults that cameras measured, numbered in order of importance. Rules:
- Write exactly one instruction for every numbered correction, in the same order. Never merge two corrections (left and right are separate) and never add one.
- Each instruction: one clear word-of-command style sentence of 8 to 25 words, saying which body part to move and how, built from its "cue" and the précis wording. Do not write any numbers or measurements; the app adds them.
- "summary": one or two sentences: the overall picture and the single most important fix, no numbers.
- Use only these facts. Never mention a check that is not listed, never judge the score or the verdict.
- Plain, simple English. No markdown."""

def facts(result, rule_based: Coaching) -> dict:
    """The only information the AI coach is given."""
    return {
        "position": result.title,
        "verdict": result.verdict,
        "corrections": [
            {
                "n": i,
                "check": c.title,
                "status": c.status,
                "too": "much" if c.direction == "high" else "little",
                "cue": c.cue,
                "precis": c.instruction,
            }
            for i, c in enumerate(rule_based.corrections, 1)
        ],
    }


def response_schema(n: int) -> dict:
    """JSON the model must produce: exactly one instruction per fault."""
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "corrections": {"type": "array", "items": {"type": "string"}, "minItems": n, "maxItems": n},
        },
        "required": ["summary", "corrections"],
    }


_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _allowed_numbers(fact_sheet: dict) -> set[float]:
    text = json.dumps(fact_sheet, ensure_ascii=False)
    return {float(x) for x in _NUMBER.findall(text)}


_NUMBERING = re.compile(r"^\s*(?:step\s*)?\d{1,2}[.):]\s+", re.I)  # "1. " in front of a sentence is not a measurement

# the body part an instruction is about: it must be the one its fault is about
_PARTS = {
    "heel": "heels?", "toe": "toes?|feet|foot", "knee": "knees?", "elbow": "elbows?|arms?", "arm": "arms?|elbows?",
    "hand": "hands?|wrists?|fingers?|forefinger", "wrist": "hands?|wrists?", "chin": "chin|neck|head",
    "neck": "neck|chin|head", "shoulder": "shoulders?", "chest": "chest|body|stomach|trunk|upright",
    "stomach": "chest|body|stomach|trunk|upright", "pace": "pace|step|stride", "weight": "weight|body|lean",
}
_PRAISE = re.compile(r"\b(passed|is perfect|was perfect|perfectly|well done|excellent|flawless|no (faults|errors|mistakes))\b", re.I)


def _same_part(cue: str, step: str) -> bool:
    parts = [pattern for word, pattern in _PARTS.items() if re.search(rf"\b{word}s?\b", cue, re.I)]
    return not parts or any(re.search(rf"\b({pattern})\b", step, re.I) for pattern in parts)


_SIDE = {"left": re.compile(r"\bleft\b", re.I), "right": re.compile(r"\bright\b", re.I)}


def check_answer(answer: dict, fact_sheet: dict) -> str:
    """Why an AI answer must be rejected ("" = it is fine)."""
    if not isinstance(answer, dict):
        return "not a JSON object"
    summary, steps = answer.get("summary"), answer.get("corrections")
    if not isinstance(summary, str) or not summary.strip():
        return "no summary"
    if not isinstance(steps, list) or not all(isinstance(s, str) and s.strip() for s in steps):
        return "corrections are not a list of sentences"
    if fact_sheet.get("verdict") != "PASS" and _PRAISE.search(summary):
        return "the summary praises a result that did not pass"
    if len(steps) != len(fact_sheet["corrections"]):
        return f"gave {len(steps)} corrections for {len(fact_sheet['corrections'])} faults"
    if len({" ".join(x.lower().split()) for x in steps}) != len(steps):
        return "two corrections have the same instruction"
    allowed = _allowed_numbers(fact_sheet)
    for text in [summary, *steps]:
        for n in _NUMBER.findall(_NUMBERING.sub("", str(text))):
            if not any(abs(float(n) - a) < 1e-6 for a in allowed):
                return f"mentioned a number ({n}) that was not measured"
    for step, fact in zip(steps, fact_sheet["corrections"]):
        if len(step.split()) < 4:
            return f"instruction too vague: {step!r}"
        if not _same_part(fact["cue"], step):
            return f"instruction {fact['n']} is not about its fault"
        # left/right must survive exactly: a swapped side is a wrong instruction
        for side, other in (("left", "right"), ("right", "left")):
            in_cue = _SIDE[side].search(fact["cue"]) and not _SIDE[other].search(fact["cue"])
            if in_cue and (not _SIDE[side].search(step) or _SIDE[other].search(step)):
                return f"instruction {fact['n']} does not keep the {side} side"
    return ""


def ai_coaching(result, model, language: str = "English") -> Coaching:
    """Coaching phrased by the local model; falls back to the drill cues on any problem.

    The AI phrases English only. Hindi and Hinglish come from the hand-written cue
    tables: the local model's drill Hindi was not reliable (it swapped sides).

    The model only rewrites the wording of each correction and the summary. The
    measured and target values, what is already correct, what the instructor must
    check and what no camera saw always come from the measurements themselves."""
    base = rule_coaching(result, language)
    if language != "English" or result.verdict == "NOT EVALUABLE" or not base.corrections:
        return base  # nothing to phrase: the drill cues already say it
    fact_sheet = facts(result, base)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(position=result.title)},
        {"role": "user", "content": json.dumps(fact_sheet, ensure_ascii=False, indent=1)},
    ]
    try:
        answer = model.chat_json(messages, response_schema(len(base.corrections)))
    except Exception as exc:  # noqa: BLE001 - model offline, timeout, bad JSON
        base.note = f"AI coach unavailable ({exc}); showing drill cues."
        return base
    problem = check_answer(answer, fact_sheet)
    if problem:
        base.note = f"AI answer rejected ({problem}); showing drill cues."
        return base
    summary = answer["summary"].strip()
    if result.verdict == "WRONG POSITION":
        summary = f"{base.summary} {summary}"
    steps = []
    for text, c in zip(answer["corrections"], base.corrections):
        text = _NUMBERING.sub("", text.strip()).rstrip(".।")
        steps.append(f"{text}. {_detail(c, language)}")
    return Coaching(
        base.position, base.verdict, base.score, summary, steps, base.good, base.instructor_checks, base.not_seen,
        source=f"AI coach ({model.name})", corrections=base.corrections,
    )  # fmt: skip


def to_dict(coaching: Coaching) -> dict:
    return asdict(coaching)
