import numpy as np
import pytest

from backend.drill.rules import Position
from backend.voice import Segmenter, match_command


@pytest.mark.parametrize(
    "text,position",
    [
        ("Savdhan!", Position.SAVDHAN), ("सावधान", Position.SAVDHAN), ("sawadhan", Position.SAVDHAN),
        ("Vishram.", Position.VISHRAM), ("विश्राम", Position.VISHRAM),
        ("Aaram se", Position.AARAM_SE), ("आराम से", Position.AARAM_SE),
        ("Samne salute", Position.SALUTE), ("सामने सलामी", Position.SALUTE),
        ("Tej chaal", Position.TEJ_CHAAL), ("तेज चाल", Position.TEJ_CHAAL),
        ("Dheere chal", Position.DHIRE_CHAAL), ("धीरे चाल", Position.DHIRE_CHAAL),
        ("ok squad, vishram now", Position.VISHRAM),
    ],
)
def test_commands_are_matched(text, position):
    cmd = match_command(text)
    assert cmd is not None and cmd.position == position and not cmd.halt


def test_halt_and_noise():
    assert match_command("Tham!").halt
    assert match_command("थम").halt
    assert match_command("good morning everyone") is None
    assert match_command("") is None


def test_segmenter_cuts_one_utterance():
    seg = Segmenter()
    rng = np.random.default_rng(0)
    quiet = (rng.normal(0, 30, 16000)).astype(np.int16)
    loud = (rng.normal(0, 6000, 8000)).astype(np.int16)
    out = seg.feed(quiet) + seg.feed(loud) + seg.feed(quiet)
    assert len(out) == 1 and 0.4 < len(out[0]) / 16000 < 1.6
    assert seg.feed(quiet) == []


def test_prompt_echo_is_not_a_command():
    assert match_command("आराम से, सामने सलामी, " * 6) is None
