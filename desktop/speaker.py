"""Call drill commands through the speaker with the Hindi voice built into Windows."""

from __future__ import annotations

import logging

from PySide6.QtCore import QLocale, QObject, QTimer, Signal
from PySide6.QtTextToSpeech import QTextToSpeech, QVoice

from backend.drill.rules import Position

LOGGER = logging.getLogger("drilleval")

# The word of command, always in Hindi whatever language the app is shown in
COMMANDS = {
    Position.SAVDHAN: "सावधान!",
    Position.VISHRAM: "विश्राम!",
    Position.AARAM_SE: "आराम से!",
    Position.SALUTE: "सामने, सैल्यूट!",
    Position.SALUTE_RIGHT: "दाहिने, सैल्यूट!",
    Position.SALUTE_LEFT: "बाएँ, सैल्यूट!",
    Position.TURN_RIGHT: "दाहिने, मुड़!",
    Position.TURN_LEFT: "बाएँ, मुड़!",
    Position.ABOUT_TURN: "पीछे, मुड़!",
    Position.THAM: "थम!",
    Position.TEJ_CHAAL: "तेज़, चल!",
    Position.DHIRE_CHAAL: "धीरे, चल!",
}


class CommandSpeaker(QObject):
    speaking = Signal(bool)  # True while the speaker is sounding, so the microphone can ignore it

    ENGINES = ("winrt", "sapi")

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.engine: QTextToSpeech | None = None
        self._busy = False
        self._done = None

    def _load(self) -> QTextToSpeech | None:
        """An engine set to a Hindi voice, or None. Looked for again each time until one is
        found, so adding the voice in Windows does not need a restart."""
        if self.engine is not None:
            return self.engine
        for name in self.ENGINES:
            if name not in QTextToSpeech.availableEngines():
                continue
            engine = QTextToSpeech(name, self)
            hindi = [loc for loc in engine.availableLocales() if loc.language() == QLocale.Language.Hindi]
            if not hindi:
                engine.deleteLater()
                continue
            engine.setLocale(hindi[0])
            voices = engine.availableVoices()
            male = [v for v in voices if v.gender() == QVoice.Gender.Male]
            if male or voices:
                engine.setVoice((male or voices)[0])
            engine.setRate(-0.25)  # a word of command is drawn out
            engine.setVolume(1.0)
            engine.stateChanged.connect(self._state_changed)
            self.engine = engine
            return engine
        return None

    def say(self, position: Position, done=None) -> bool:
        """Call the command, then run `done`. False if Windows has no Hindi voice."""
        engine = self._load()
        if engine is None:
            return False
        if self._busy:
            return True  # still calling the last one
        self._busy, self._done = True, done
        self.speaking.emit(True)
        engine.say(COMMANDS[position])
        return True

    def _state_changed(self, state) -> None:
        if not self._busy or state not in (QTextToSpeech.State.Ready, QTextToSpeech.State.Error):
            return
        if state == QTextToSpeech.State.Error:
            LOGGER.error("Could not speak the command: %s", self.engine.errorString())
        QTimer.singleShot(0, self._finish)

    def _finish(self) -> None:
        if not self._busy:
            return
        done, self._busy, self._done = self._done, False, None
        self.speaking.emit(False)
        if done is not None:
            done()
