"""Keypoint schemas and a named-joint view of a detected pose.

Rules ask for joints by name ("left_heel"), never by index, so the same rules
work with the 17-point COCO model and the 26-point Halpe model (which adds
heels, big toes and small toes, needed for foot angle and heel contact).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

COCO17 = (
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
)  # fmt: skip

HALPE26 = COCO17 + (
    "head", "neck", "hip",
    "left_big_toe", "right_big_toe", "left_small_toe", "right_small_toe",
    "left_heel", "right_heel",
)  # fmt: skip

SCHEMAS = {"coco17": COCO17, "halpe26": HALPE26}

# Lines drawn for the skeleton overlay.
BONES = (
    ("left_shoulder", "right_shoulder"), ("left_hip", "right_hip"),
    ("left_shoulder", "left_hip"), ("right_shoulder", "right_hip"),
    ("left_shoulder", "left_elbow"), ("left_elbow", "left_wrist"),
    ("right_shoulder", "right_elbow"), ("right_elbow", "right_wrist"),
    ("left_hip", "left_knee"), ("left_knee", "left_ankle"),
    ("right_hip", "right_knee"), ("right_knee", "right_ankle"),
    ("left_ankle", "left_heel"), ("left_ankle", "left_big_toe"),
    ("right_ankle", "right_heel"), ("right_ankle", "right_big_toe"),
    ("nose", "left_eye"), ("nose", "right_eye"),
)  # fmt: skip

MIN_CONFIDENCE = 0.4


@dataclass
class Pose:
    """One person in one image."""

    keypoints: np.ndarray  # (K, 3): x, y, confidence in image pixels
    schema: str = "coco17"
    bbox: np.ndarray = field(default_factory=lambda: np.zeros(4))  # x1, y1, x2, y2
    score: float = 1.0

    def __post_init__(self) -> None:
        self.keypoints = np.asarray(self.keypoints, dtype=float)
        self._index = {name: i for i, name in enumerate(SCHEMAS[self.schema])}

    def has(self, *names: str, min_conf: float = MIN_CONFIDENCE) -> bool:
        return all(n in self._index and self.keypoints[self._index[n], 2] >= min_conf for n in names)

    def xy(self, name: str) -> np.ndarray:
        return self.keypoints[self._index[name], :2]

    def conf(self, name: str) -> float:
        i = self._index.get(name)
        return float(self.keypoints[i, 2]) if i is not None else 0.0

    def mid(self, a: str, b: str) -> np.ndarray:
        return (self.xy(a) + self.xy(b)) / 2.0

    @property
    def foot_point(self) -> np.ndarray:
        """Image point on the floor between the feet (for floor tracking)."""
        if self.has("left_ankle", "right_ankle"):
            return self.mid("left_ankle", "right_ankle")
        return np.array([(self.bbox[0] + self.bbox[2]) / 2.0, self.bbox[3]])

    @property
    def height_px(self) -> float:
        """Approximate standing height in pixels (nose/eyes to ankles), for scale."""
        top = [self.xy(n)[1] for n in ("nose", "left_eye", "right_eye") if self.has(n)]
        bottom = [self.xy(n)[1] for n in ("left_ankle", "right_ankle") if self.has(n)]
        if top and bottom:
            return float(np.mean(bottom) - np.min(top)) * 1.08  # nose sits ~8% below the top of the head
        return float(self.bbox[3] - self.bbox[1])
