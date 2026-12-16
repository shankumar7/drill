"""The app calls drill commands, and does not listen to itself."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", reason="Qt system libraries not available")

from backend.drill.rules import Position  # noqa: E402


def test_every_position_has_a_hindi_word_of_command():
    from desktop.speaker import COMMANDS

    assert set(COMMANDS) == set(Position)
    assert COMMANDS[Position.SAVDHAN].startswith("सावधान") and COMMANDS[Position.VISHRAM].startswith("विश्राम")


def test_speaking_then_evaluating_and_the_microphone_is_ignored(monkeypatch):
    from desktop.speaker import CommandSpeaker
    from desktop.voice import VoiceListener

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    said, events = [], []

    class Engine:
        def say(self, text):
            said.append(text)

        def errorString(self):
            return ""

    speaker = CommandSpeaker()
    speaker.engine = Engine()
    speaker.speaking.connect(events.append)
    assert speaker.say(Position.VISHRAM, lambda: events.append("evaluate"))
    speaker.say(Position.SAVDHAN)  # pressed again while still speaking: ignored
    from PySide6.QtTextToSpeech import QTextToSpeech

    speaker._state_changed(QTextToSpeech.State.Ready)
    app.processEvents()
    assert said == ["विश्राम!"] and events == [True, False, "evaluate"]

    listener = VoiceListener(settings=None)
    fed = []
    listener.io = type("IO", (), {"readAll": lambda self: np.ones(1600, np.int16).tobytes()})()
    listener.worker = object()
    listener.segmenter.feed = lambda samples: fed.append(samples) or []
    listener.set_speaking(True)
    listener._pump()
    listener.set_speaking(False)
    listener._pump()  # the echo just after is ignored too
    assert not fed


def test_without_a_hindi_voice_it_says_so(monkeypatch):
    from desktop.speaker import CommandSpeaker

    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(CommandSpeaker, "ENGINES", ())
    assert CommandSpeaker().say(Position.SAVDHAN) is False
