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
        ("Dayne salute", Position.SALUTE_RIGHT), ("बाएँ सैल्यूट", Position.SALUTE_LEFT),
        ("Dahine mud!", Position.TURN_RIGHT), ("बाएँ मुड़", Position.TURN_LEFT),
        ("Peeche mud", Position.ABOUT_TURN), ("पीछे मुड़", Position.ABOUT_TURN),
        ("Tham!", Position.THAM), ("थम", Position.THAM),
    ],
)
def test_commands_are_matched(text, position):
    cmd = match_command(text)
    assert cmd is not None and cmd.position == position and not cmd.halt


def test_halt_and_noise():
    assert match_command("Stop!").halt
    assert match_command("रुको").halt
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


def test_voice_profile_accepts_owner_and_rejects_others(tmp_path):
    from backend.voice.speaker import VoiceProfile

    rng = np.random.default_rng(1)
    owner = rng.normal(size=192)
    profile = VoiceProfile(tmp_path / "p.npy")
    assert not profile.enrolled
    profile.set([owner + rng.normal(scale=0.3, size=192) for _ in range(5)])
    assert VoiceProfile(tmp_path / "p.npy").enrolled  # persisted
    assert profile.matches(owner + rng.normal(scale=0.3, size=192))
    assert not profile.matches(rng.normal(size=192))
    profile.clear()
    assert not (tmp_path / "p.npy").exists()
