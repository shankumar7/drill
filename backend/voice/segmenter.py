"""Cut a continuous microphone stream into spoken utterances (simple energy gate)."""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 16000


class Segmenter:
    """Feed 16 kHz mono int16 audio; ``feed`` returns finished utterances as float32 arrays."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, end_silence_s: float = 0.6, min_s: float = 0.25, max_s: float = 6.0) -> None:
        self.rate = sample_rate
        self.frame = int(sample_rate * 0.03)
        self.end_frames = int(end_silence_s / 0.03)
        self.min_frames = int(min_s / 0.03)
        self.max_frames = int(max_s / 0.03)
        self.noise = 150.0  # running noise floor (RMS, int16 units)
        self._buf = np.zeros(0, dtype=np.int16)
        self._speech: list[np.ndarray] = []
        self._pre: list[np.ndarray] = []  # a little lead-in so the first syllable is kept
        self._silent = 0
        self.level = 0.0  # last RMS, for a level meter

    def _threshold(self) -> float:
        return max(400.0, self.noise * 3.0)

    def feed(self, samples: np.ndarray) -> list[np.ndarray]:
        self._buf = np.concatenate([self._buf, samples.astype(np.int16, copy=False)])
        out: list[np.ndarray] = []
        while len(self._buf) >= self.frame:
            chunk, self._buf = self._buf[: self.frame], self._buf[self.frame :]
            rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            self.level = rms
            loud = rms > self._threshold()
            if not self._speech:
                if loud:
                    self._speech = [*self._pre, chunk]
                    self._pre = []
                    self._silent = 0
                else:
                    self.noise = 0.98 * self.noise + 0.02 * rms
                    self._pre = (self._pre + [chunk])[-8:]
                continue
            self._speech.append(chunk)
            self._silent = 0 if loud else self._silent + 1
            if self._silent >= self.end_frames or len(self._speech) >= self.max_frames:
                if len(self._speech) - self._silent >= self.min_frames:
                    out.append(np.concatenate(self._speech).astype(np.float32) / 32768.0)
                self._speech, self._silent = [], 0
        return out
