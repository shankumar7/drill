"""Microphone listener: instructor's spoken command -> drill command (off the GUI thread)."""

from __future__ import annotations

from backend.i18n import t as tr
import logging
import queue
import time

import numpy as np
from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

from backend.voice import SAMPLE_RATE, Segmenter, VoiceCommand, match_command
from backend.voice.recognizer import Recognizer
from backend.voice.speaker import SpeakerEncoder, VoiceProfile
from desktop.settings import Settings, data_dir
from desktop.threads import retire

LOGGER = logging.getLogger("drilleval")


class RecognitionWorker(QThread):
    """Holds the speech model and turns queued utterances into text and commands."""

    status = Signal(str)
    heard = Signal(str)
    command = Signal(object)  # VoiceCommand
    failed = Signal(str)
    enroll_progress = Signal(int, int)  # captured, needed
    enrolled = Signal()

    ENROLL_CLIPS = 5

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.profile = VoiceProfile(data_dir() / "voice_profile.npy")
        self.encoder = SpeakerEncoder(data_dir() / "models" / "ecapa", settings.device)
        self.enrolling = False
        self._clips: list = []
        self.recognizer = Recognizer(settings.voice_model, data_dir() / "models" / "whisper", settings.device)
        self.jobs: queue.Queue = queue.Queue()

    def submit(self, audio: np.ndarray) -> None:
        if self.jobs.qsize() < 3:  # drop stale audio instead of falling behind
            self.jobs.put(audio)

    def stop(self) -> None:
        self.jobs.put(None)

    def start_enrollment(self) -> None:
        self._clips = []
        self.enrolling = True
        self.enroll_progress.emit(0, self.ENROLL_CLIPS)

    def _enroll(self, audio) -> None:
        if len(audio) < 8000:  # under 0.5 s: too short to characterise a voice
            self.status.emit(tr('Too short: say the command again'))
            return
        self._clips.append(self.encoder.embed(audio))
        self.enroll_progress.emit(len(self._clips), self.ENROLL_CLIPS)
        if len(self._clips) >= self.ENROLL_CLIPS:
            self.enrolling = False
            self.profile.set(self._clips)
            self.enrolled.emit()

    def run(self) -> None:
        try:
            self.status.emit(tr('Loading voice model…'))
            self.recognizer.load()
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("Voice model failed to load")
            self.failed.emit(tr('Voice model not available ({0}: {1})', type(exc).__name__, exc))
            return
        self.status.emit(tr('Listening…'))
        while True:
            audio = self.jobs.get()
            if audio is None:
                return
            try:
                if self.enrolling:
                    self._enroll(audio)
                    continue
                if self.settings.voice_lock and self.profile.enrolled:
                    score = self.profile.score(self.encoder.embed(audio))
                    if score < self.settings.voice_threshold:
                        self.status.emit(tr("Ignored: not the instructor's voice ({0:.2f})", score))
                        continue
                text = self.recognizer.transcribe(audio)
            except Exception:  # noqa: BLE001 - keep listening
                LOGGER.exception("Speech recognition failed")
                continue
            if not text:
                continue
            self.heard.emit(text)
            cmd = match_command(text)
            if cmd is not None:
                self.command.emit(cmd)


class VoiceListener(QObject):
    """Captures the default microphone and emits recognised drill commands."""

    status = Signal(str)  # for the sidebar
    heard = Signal(str)
    command = Signal(object)  # VoiceCommand
    level = Signal(float)
    enroll_progress = Signal(int, int)
    enrolled = Signal()

    ECHO_S = 0.8

    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.worker: RecognitionWorker | None = None
        self.source: QAudioSource | None = None
        self.io = None
        self.segmenter = Segmenter()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._pump)
        self.active = False
        self._speaking = False
        self._deaf_until = 0.0

    def set_speaking(self, speaking: bool) -> None:
        """While the app calls a command, and for a moment after (echo), do not listen:
        it would hear itself and take that for the instructor."""
        self._speaking = speaking
        if not speaking:
            self._deaf_until = time.monotonic() + self.ECHO_S

    def start(self) -> None:
        if self.active:
            return
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.status.emit(tr('No microphone found'))
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(SAMPLE_RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()  # fall back; _pump resamples
        self.fmt = fmt
        self.segmenter = Segmenter()
        self.source = QAudioSource(device, fmt, self)
        self.io = self.source.start()
        self.worker = RecognitionWorker(self.settings)
        self.worker.status.connect(self.status)
        self.worker.heard.connect(self.heard)
        self.worker.command.connect(self.command)
        self.worker.failed.connect(self._failed)
        self.worker.enroll_progress.connect(self.enroll_progress)
        self.worker.enrolled.connect(self.enrolled)
        self.worker.start()
        self.timer.start(40)
        self.active = True
        self.status.emit(tr('Mic: {0}', device.description()))

    def enroll(self) -> None:
        """Record the instructor's voice: the next few spoken commands become the profile."""
        self.start()
        if self.worker is not None:
            self.worker.start_enrollment()

    def profile_enrolled(self) -> bool:
        return VoiceProfile(data_dir() / "voice_profile.npy").enrolled

    def clear_profile(self) -> None:
        VoiceProfile(data_dir() / "voice_profile.npy").clear()
        if self.worker is not None:
            self.worker.profile.clear()

    def _failed(self, message: str) -> None:
        self.stop()
        self.status.emit(message)

    def stop(self) -> None:
        if not self.active:
            return
        self.active = False
        self.timer.stop()
        if self.source is not None:
            self.source.stop()
            self.source = None
        self.io = None
        if self.worker is not None:
            self.worker.stop()
            retire(self.worker)
            self.worker = None
        self.status.emit(tr('Voice off'))

    def _pump(self) -> None:
        if self.io is None or self.worker is None:
            return
        data = bytes(self.io.readAll())
        if self._speaking or time.monotonic() < self._deaf_until:
            self.segmenter = Segmenter()  # forget any half-heard phrase
            return
        if not data:
            return
        fmt = self.fmt
        width = fmt.bytesPerSample()
        if fmt.sampleFormat() == QAudioFormat.SampleFormat.Int16:
            samples = np.frombuffer(data[: len(data) // width * width], dtype=np.int16)
        elif fmt.sampleFormat() == QAudioFormat.SampleFormat.Float:
            samples = (np.frombuffer(data[: len(data) // 4 * 4], dtype=np.float32) * 32767).astype(np.int16)
        else:
            return
        ch = max(1, fmt.channelCount())
        if ch > 1:
            samples = samples[: len(samples) // ch * ch].reshape(-1, ch).mean(axis=1).astype(np.int16)
        if fmt.sampleRate() != SAMPLE_RATE:
            idx = np.linspace(0, len(samples) - 1, int(len(samples) * SAMPLE_RATE / fmt.sampleRate())).astype(int)
            samples = samples[idx] if len(samples) else samples
        for utterance in self.segmenter.feed(samples):
            self.worker.submit(utterance)
        self.level.emit(self.segmenter.level)
