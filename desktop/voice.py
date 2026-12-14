"""Microphone listener: instructor's spoken command -> drill command (off the GUI thread)."""

from __future__ import annotations

import logging
import queue

import numpy as np
from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

from backend.voice import SAMPLE_RATE, Segmenter, VoiceCommand, match_command
from backend.voice.recognizer import Recognizer
from desktop.settings import Settings, data_dir
from desktop.threads import retire

LOGGER = logging.getLogger("drilleval")


class RecognitionWorker(QThread):
    """Holds the speech model and turns queued utterances into text and commands."""

    status = Signal(str)
    heard = Signal(str)
    command = Signal(object)  # VoiceCommand
    failed = Signal(str)

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.recognizer = Recognizer(settings.voice_model, data_dir() / "models" / "whisper", settings.device)
        self.jobs: queue.Queue = queue.Queue()

    def submit(self, audio: np.ndarray) -> None:
        if self.jobs.qsize() < 3:  # drop stale audio instead of falling behind
            self.jobs.put(audio)

    def stop(self) -> None:
        self.jobs.put(None)

    def run(self) -> None:
        try:
            self.status.emit("Loading voice model…")
            self.recognizer.load()
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("Voice model failed to load")
            self.failed.emit(f"Voice model not available ({type(exc).__name__}: {exc})")
            return
        self.status.emit("Listening…")
        while True:
            audio = self.jobs.get()
            if audio is None:
                return
            try:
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

    def start(self) -> None:
        if self.active:
            return
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.status.emit("No microphone found")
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
        self.worker.start()
        self.timer.start(40)
        self.active = True
        self.status.emit(f"Mic: {device.description()}")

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
        self.status.emit("Voice off")

    def _pump(self) -> None:
        if self.io is None or self.worker is None:
            return
        data = bytes(self.io.readAll())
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
