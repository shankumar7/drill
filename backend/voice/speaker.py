"""Speaker verification: is this the enrolled instructor's voice? (ECAPA-TDNN embeddings)"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

LOGGER = logging.getLogger("drilleval")
DEFAULT_THRESHOLD = 0.35  # cosine similarity; same speaker is typically 0.5+, others below 0.3


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


class VoiceProfile:
    """The enrolled instructor voice: the mean embedding of several utterances."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.embedding: np.ndarray | None = None
        if path.exists():
            try:
                self.embedding = np.load(path)
            except (OSError, ValueError):
                self.embedding = None

    @property
    def enrolled(self) -> bool:
        return self.embedding is not None

    def set(self, embeddings: list[np.ndarray]) -> None:
        mean = np.mean([e / (np.linalg.norm(e) + 1e-9) for e in embeddings], axis=0)
        self.embedding = mean
        self.path.parent.mkdir(parents=True, exist_ok=True)
        np.save(self.path, mean)

    def clear(self) -> None:
        self.embedding = None
        self.path.unlink(missing_ok=True)

    def score(self, embedding: np.ndarray) -> float:
        return cosine(self.embedding, embedding) if self.embedding is not None else 0.0

    def matches(self, embedding: np.ndarray, threshold: float = DEFAULT_THRESHOLD) -> bool:
        return self.score(embedding) >= threshold


class SpeakerEncoder:
    """Turns an utterance (16 kHz float32) into a voice embedding, on the GPU when possible."""

    def __init__(self, model_dir: Path, device: str = "auto") -> None:
        self.model_dir = model_dir
        self.device = device
        self.model = None

    def load(self) -> None:
        import torch
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy

        dev = "cuda:0" if self.device in ("auto", "cuda") and torch.cuda.is_available() else "cpu"
        self.model = EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb", savedir=str(self.model_dir),
            run_opts={"device": dev}, local_strategy=LocalStrategy.COPY,
        )  # fmt: skip
        self.dev = dev
        LOGGER.info("Speaker model loaded on %s", dev)

    def embed(self, audio: np.ndarray) -> np.ndarray:
        import torch

        if self.model is None:
            self.load()
        with torch.no_grad():
            wav = torch.from_numpy(audio.astype(np.float32)).unsqueeze(0).to(self.dev)
            return self.model.encode_batch(wav).squeeze().cpu().numpy()
