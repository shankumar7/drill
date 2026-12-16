"""Match recognised speech (Hindi script, Hinglish or English) to a drill command."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from backend.drill.rules import Position


@dataclass(frozen=True)
class VoiceCommand:
    position: Position | None  # None for the halt command
    halt: bool
    phrase: str  # the phrase it was matched on
    score: float


# command -> spoken forms (romanised spellings and Devanagari, as Whisper may write either)
ALIASES: dict[str, tuple[str, ...]] = {
    "savdhan": ("savdhan", "savadhan", "sawdhan", "saavdhan", "sawadhan", "सावधान", "attention"),
    "vishram": ("vishram", "vishraam", "vishraam se", "vishraam", "विश्राम", "विश्राम से", "stand at ease"),
    "aaram_se": ("aaram se", "aram se", "aaraam se", "aaram say", "आराम से", "आराम", "stand easy"),
    "salute": ("salute", "samne salute", "saamne salaami", "samne salami", "salami", "सामने सलामी", "सलामी", "सैल्यूट", "सामने सैल्यूट"),
    "dayne_salute": ("dayne salute", "dahine salute", "daayen salute", "daine salute", "salute to the right", "दाएँ सैल्यूट", "दाहिने सैल्यूट", "दाएं सलामी"),
    "bayne_salute": ("bayne salute", "baaye salute", "baen salute", "bayen salute", "salute to the left", "बाएँ सैल्यूट", "बाएं सलामी"),
    "dayne_mudh": ("dayne mud", "dahine mud", "daayen mud", "daine mur", "dahine mur", "right turn", "दाएँ मुड़", "दाहिने मुड़", "दाएं मुड"),
    "bayne_mudh": ("bayne mud", "baaye mud", "baen mur", "bayen mud", "left turn", "बाएँ मुड़", "बाएं मुड"),
    "piche_mudh": ("piche mud", "peeche mud", "pichhe mur", "peeche mur", "about turn", "पीछे मुड़", "पीछे मुड"),
    "tej_chaal": ("tej chal", "tej chaal", "tez chal", "tez chaal", "quick march", "तेज चाल", "तेज़ चाल", "तेज चल", "तेज़ चल"),
    "dhire_chaal": ("dheere chal", "dhire chal", "dheere chaal", "dhire chaal", "slow march", "धीरे चाल", "धीरे चल", "धीमे चल"),
    "tham": ("tham", "thum", "thaam", "थम", "थाम", "तम", "तुम", "टम"),  # the drill: halting from the march
    "halt": ("halt", "stop", "रुक", "रुको"),  # stops the cameras
}

MIN_SCORE = 0.75

_KEEP = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(text: str) -> str:
    return " ".join(_KEEP.sub(" ", text.lower().replace("_", " ")).split())


def _best_window(words: list[str], alias: str) -> float:
    n = len(alias.split())
    best = 0.0
    for size in {max(1, n - 1), n, n + 1}:
        for i in range(0, max(1, len(words) - size + 1)):
            chunk = " ".join(words[i : i + size])
            if chunk:
                best = max(best, SequenceMatcher(None, chunk, alias).ratio())
    return best


def match_command(text: str, min_score: float = MIN_SCORE) -> VoiceCommand | None:
    """Return the drill command the text is closest to, or None if it is not a command."""
    words = normalize(text).split()
    # a command is short; long or repetitive text is speech (or Whisper echoing its prompt)
    if not words or len(words) > 8 or len(set(words)) * 2 < len(words):
        return None
    best: tuple[float, str, str] | None = None
    for key, aliases in ALIASES.items():
        for alias in aliases:
            score = _best_window(words, normalize(alias))
            # a longer alias that matches fully beats a short one found inside it
            if best is None or score > best[0] + 1e-9 or (abs(score - best[0]) < 1e-9 and len(alias) > len(best[2])):
                best = (score, key, alias)
    if best is None or best[0] < min_score:
        return None
    score, key, alias = best
    if key == "halt":
        return VoiceCommand(None, True, alias, score)
    return VoiceCommand(Position(key), False, alias, score)
