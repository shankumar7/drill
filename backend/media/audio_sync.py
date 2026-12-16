"""Align camera views of the same take using their audio tracks.

Phones started by hand begin recording at different moments. Every view hears
the same words of command and the same foot stamps, so the offset between two
recordings is the lag that best lines up their loudness envelopes.

Method: decode mono audio at 8 kHz with ffmpeg, compute an onset envelope
(positive change of log energy in 10 ms hops, which emphasises stamps and
commands over steady room noise), and find the peak of the normalised
cross-correlation. The confidence is how far that peak stands above the
next-best peak.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 8000
HOP = 80  # 10 ms


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:  # bundled binary, so Windows machines need no separate install
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("ffmpeg not found: install ffmpeg or `pip install imageio-ffmpeg`") from exc


def load_audio(path: str | Path) -> np.ndarray | None:
    """Mono float32 samples at SAMPLE_RATE, or None if the file has no audio."""
    cmd = [_ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode != 0 or not proc.stdout:
        return None
    return np.frombuffer(proc.stdout, dtype=np.float32)


def onset_envelope(samples: np.ndarray) -> np.ndarray:
    n = len(samples) // HOP
    if n < 2:
        return np.zeros(0)
    energy = np.square(samples[: n * HOP].reshape(n, HOP)).mean(axis=1)
    log_e = np.log10(energy + 1e-8)
    onset = np.maximum(np.diff(log_e, prepend=log_e[0]), 0.0)
    onset -= onset.mean()
    std = onset.std()
    return onset / std if std > 0 else onset


@dataclass(slots=True)
class SyncResult:
    offset: float  # seconds to add to the other view's timeline to land on the reference timeline
    confidence: float  # peak-to-second-peak ratio; > 1.5 is reliable


def estimate_offset(reference: np.ndarray, other: np.ndarray, max_lag_s: float = 30.0) -> SyncResult:
    """Offset of ``other`` relative to ``reference`` from their onset envelopes.

    An event at time t_o in ``other`` happens at t_o + offset in ``reference``.
    """
    a, b = onset_envelope(reference), onset_envelope(other)
    if len(a) < 10 or len(b) < 10:
        return SyncResult(0.0, 0.0)
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    corr = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
    max_lag = int(max_lag_s * SAMPLE_RATE / HOP)
    lags = np.concatenate([np.arange(0, min(max_lag, len(a))), np.arange(-min(max_lag, len(b)) + 1, 0)])
    values = corr[lags % n]
    best = int(np.argmax(values))
    peak = values[best]
    # second-best peak at least 0.3 s away
    mask = np.abs(lags - lags[best]) > int(0.3 * SAMPLE_RATE / HOP)
    second = values[mask].max() if mask.any() else 0.0
    confidence = float(peak / second) if second > 0 else float("inf")
    return SyncResult(offset=lags[best] * HOP / SAMPLE_RATE, confidence=confidence)


def align_views(paths: dict[str, str | Path], reference: str | None = None) -> dict[str, SyncResult]:
    """Offsets for every view onto the reference view's clock (reference gets 0).

    The reference defaults to the longest recording, which most likely covers
    the whole drill.
    """
    audio = {view: load_audio(p) for view, p in paths.items()}
    usable = {v: a for v, a in audio.items() if a is not None and len(a) > SAMPLE_RATE // 2}
    if not usable:
        return {v: SyncResult(0.0, 0.0) for v in paths}
    ref = reference if reference in usable else max(usable, key=lambda v: len(usable[v]))
    out = {}
    for view in paths:
        if view == ref:
            out[view] = SyncResult(0.0, float("inf"))
        elif view in usable:
            out[view] = estimate_offset(usable[ref], usable[view])
        else:
            out[view] = SyncResult(0.0, 0.0)
    return out
