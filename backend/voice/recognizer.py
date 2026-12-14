"""Offline speech recognition (OpenAI Whisper on the GPU) tuned for drill commands."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

LOGGER = logging.getLogger("drilleval")

# Priming text: makes Whisper expect these words instead of guessing similar-sounding ones.
PROMPT = "सावधान, विश्राम, आराम से, सामने सलामी, तेज चाल, धीरे चाल, थम. Savdhan, Vishram, Aaram se, Salute, Tej chaal, Dheere chaal, Tham."


class Recognizer:
    def __init__(self, model_name: str, model_dir: Path, device: str = "auto") -> None:
        self.model_name = model_name
        self.model_dir = model_dir
        self.device = device
        self.model = None

    def load(self) -> None:
        import torch
        import whisper

        dev = "cuda" if self.device in ("auto", "cuda") and torch.cuda.is_available() else "cpu"
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.model = whisper.load_model(self.model_name, device=dev, download_root=str(self.model_dir))
        self.fp16 = dev == "cuda"
        LOGGER.info("Voice model %s loaded on %s", self.model_name, dev)

    def transcribe(self, audio: np.ndarray) -> str:
        if self.model is None:
            self.load()
        result = self.model.transcribe(
            audio.astype(np.float32), language="hi", initial_prompt=PROMPT, fp16=self.fp16,
            condition_on_previous_text=False, temperature=0.0, no_speech_threshold=0.5, compression_ratio_threshold=1.8, verbose=None,
        )  # fmt: skip
        return str(result.get("text", "")).strip()
