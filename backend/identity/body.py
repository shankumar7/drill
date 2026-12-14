"""Body-structure signature from a skeleton: limb proportions (scale-free) plus clothing colour."""

from __future__ import annotations

import cv2
import numpy as np

from backend.pose.skeleton import Pose

# limb length pairs, each divided by the body "height" (torso + thigh + shin) so distance to the camera cancels
_LIMBS = (
    ("neck", "hip"), ("left_shoulder", "left_elbow"), ("right_shoulder", "right_elbow"),
    ("left_elbow", "left_wrist"), ("right_elbow", "right_wrist"),
    ("left_hip", "left_knee"), ("right_hip", "right_knee"), ("left_knee", "left_ankle"), ("right_knee", "right_ankle"),
    ("left_shoulder", "right_shoulder"), ("left_hip", "right_hip"), ("head", "neck"),
)  # fmt: skip
N_RATIOS = len(_LIMBS)
MIN_CONF = 0.4


def limb_ratios(pose: Pose) -> np.ndarray:
    """Limb lengths relative to body height; NaN where a joint is not visible."""
    if pose.schema != "halpe26":
        return np.full(N_RATIOS, np.nan)
    lengths = []
    for a, b in _LIMBS:
        lengths.append(float(np.linalg.norm(pose.xy(a) - pose.xy(b))) if pose.has(a, b, min_conf=MIN_CONF) else np.nan)
    lengths = np.array(lengths)
    # reference length: mean of left/right (thigh + shin) + torso, when all are seen
    leg = np.nanmean([lengths[5] + lengths[7], lengths[6] + lengths[8]]) if not np.all(np.isnan([lengths[5] + lengths[7], lengths[6] + lengths[8]])) else np.nan
    ref = lengths[0] + leg
    if not np.isfinite(ref) or ref <= 1:
        return np.full(N_RATIOS, np.nan)
    return lengths / ref


def clothing_colour(pose: Pose, image: np.ndarray) -> np.ndarray | None:
    """Mean colour of torso and thighs (HSV, 6 values scaled 0-1)."""
    if not pose.has("left_shoulder", "right_shoulder", "left_hip", "right_hip", min_conf=MIN_CONF):
        return None
    h, w = image.shape[:2]

    def patch(p0: np.ndarray, p1: np.ndarray) -> np.ndarray | None:
        x0, x1 = sorted((p0[0], p1[0]))
        y0, y1 = sorted((p0[1], p1[1]))
        sx, sy = (x1 - x0) * 0.25, (y1 - y0) * 0.25
        x0, x1, y0, y1 = int(max(0, x0 + sx)), int(min(w, x1 - sx)), int(max(0, y0 + sy)), int(min(h, y1 - sy))
        if x1 - x0 < 2 or y1 - y0 < 2:
            return None
        hsv = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.float32)
        ang = hsv[:, 0] * (2 * np.pi / 180.0)
        hue = (np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) % (2 * np.pi)) / (2 * np.pi)
        return np.array([hue, hsv[:, 1].mean() / 255.0, hsv[:, 2].mean() / 255.0])

    torso = patch(pose.mid("left_shoulder", "right_shoulder"), pose.mid("left_hip", "right_hip"))
    if torso is None:
        return None
    legs = None
    if pose.has("left_knee", "right_knee", min_conf=MIN_CONF):
        legs = patch(pose.mid("left_hip", "right_hip"), pose.mid("left_knee", "right_knee"))
    return np.concatenate([torso, legs if legs is not None else torso])


def signature(pose: Pose, image: np.ndarray) -> dict:
    return {"ratios": limb_ratios(pose), "colour": clothing_colour(pose, image)}


def similarity(a: dict, b: dict) -> float | None:
    """0..1 body similarity, or None when too little is visible to compare."""
    ra, rb = a["ratios"], b["ratios"]
    both = np.isfinite(ra) & np.isfinite(rb)
    if both.sum() < 5:
        return None
    rel = np.abs(ra[both] - rb[both]) / (0.5 * (ra[both] + rb[both]) + 1e-6)
    shape = float(np.exp(-np.median(rel) / 0.10))
    ca, cb = a.get("colour"), b.get("colour")
    if ca is None or cb is None:
        return shape
    dh = np.minimum(abs(ca[[0, 3]] - cb[[0, 3]]), 1 - abs(ca[[0, 3]] - cb[[0, 3]])) * 2  # hue is circular
    d = np.concatenate([dh, abs(ca[[1, 2, 4, 5]] - cb[[1, 2, 4, 5]])])
    colour = float(np.exp(-d.mean() / 0.15))
    return 0.7 * shape + 0.3 * colour
