"""Body-structure signature from a skeleton: limb proportions (independent of distance)."""

from __future__ import annotations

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
_WIDTHS = (9, 10)  # shoulder and hip width entries of _LIMBS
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


def signature(pose: Pose) -> dict:
    return {"ratios": limb_ratios(pose)}


def similarity(a: dict, b: dict, widths: bool = True) -> float | None:
    """0..1 body-shape similarity, or None when too little is visible to compare.

    Shoulder and hip width collapse in a side view, so set ``widths=False`` when the two
    signatures come from different cameras. Clothing is ignored: cadets wear one uniform.
    """
    ra, rb = a["ratios"], b["ratios"]
    both = np.isfinite(ra) & np.isfinite(rb)
    if not widths:
        both[list(_WIDTHS)] = False
    if both.sum() < 5:
        return None
    rel = np.abs(ra[both] - rb[both]) / (0.5 * (ra[both] + rb[both]) + 1e-6)
    return float(np.exp(-np.median(rel) / 0.10))
