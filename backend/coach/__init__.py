"""Coaching feedback: drill cues, optionally phrased by a local AI model."""

from backend.coach.coach import Coaching, Correction, ai_coaching, corrections, rule_coaching
from backend.coach.local_model import DEFAULT_MODEL, DEFAULT_URL, LocalModel

__all__ = [
    "Coaching", "Correction", "ai_coaching", "corrections", "rule_coaching", "LocalModel", "DEFAULT_MODEL", "DEFAULT_URL",
]  # fmt: skip
