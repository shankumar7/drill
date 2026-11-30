"""One-Euro filter for keypoints (Casiez et al., CHI 2012).

Pose models jitter by a few pixels from frame to frame even when the cadet is
perfectly still. The One-Euro filter is an adaptive low-pass filter: when a
joint is still it smooths hard (no jitter), when it moves fast it lets the
motion through (no lag). Used for the live skeleton so it stays steady.
"""

from __future__ import annotations

import math

import numpy as np

from backend.pose.skeleton import Pose


def _alpha(cutoff: float, dt: float) -> float:
    tau = 1.0 / (2 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class OneEuroFilter:
    """Smooths an array of values over time (one filter per element)."""

    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.02, d_cutoff: float = 1.0) -> None:
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x: np.ndarray | None = None
        self.dx: np.ndarray | None = None
        self.t: float | None = None

    def reset(self) -> None:
        self.x = self.dx = self.t = None

    def __call__(self, x: np.ndarray, t: float) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        if self.x is None or self.t is None or x.shape != self.x.shape or t <= self.t:
            self.x, self.dx, self.t = x.copy(), np.zeros_like(x), t
            return x.copy()
        dt = t - self.t
        dx = (x - self.x) / dt
        a_d = _alpha(self.d_cutoff, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * np.abs(self.dx)
        tau = 1.0 / (2 * np.pi * cutoff)
        a = 1.0 / (1.0 + tau / dt)
        self.x = a * x + (1 - a) * self.x
        self.t = t
        return self.x.copy()


class PoseSmoother:
    """One-Euro smoothing of a tracked cadet's keypoints.

    Joints the model is unsure of (confidence below ``min_conf``) are passed
    through unsmoothed and do not disturb the filter. ``beta`` is scaled by the
    cadet's size in pixels, so near and far cadets are smoothed alike.
    """

    def __init__(self, min_cutoff: float = 1.2, beta: float = 2.0, min_conf: float = 0.3, reset_after_s: float = 0.5) -> None:
        self.min_cutoff, self.beta, self.min_conf, self.reset_after_s = min_cutoff, beta, min_conf, reset_after_s
        self.filter: OneEuroFilter | None = None
        self.last_t: float | None = None

    def __call__(self, pose: Pose, t: float) -> Pose:
        height = max(pose.height_px, 1.0)
        if self.filter is None or self.last_t is None or t - self.last_t > self.reset_after_s:
            self.filter = OneEuroFilter(self.min_cutoff, self.beta / height)
        self.last_t = t
        kps = pose.keypoints.copy()
        smoothed = self.filter(kps[:, :2], t)
        ok = kps[:, 2] >= self.min_conf
        kps[ok, :2] = smoothed[ok]
        # unsure joints: keep the raw point and re-seed the filter there
        self.filter.x[~ok] = pose.keypoints[~ok, :2]
        return Pose(kps, pose.schema, pose.bbox, pose.score)
