"""Synthetic drill-square simulator for testing multi-camera tracking without footage.

Floor coordinates are centimetres: x runs along the rank (right marker at small x),
y runs front-to-back. Cameras are pinhole models looking down at the squad.
Each camera is "calibrated" exactly as it will be on the parade ground: known
floor marks are clicked in the image (here: projected + pixel noise) and a
homography is fitted with GroundPlaneMapper.estimate.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from backend.calibration.ground_plane import GroundPlaneMapper
from backend.tracking import CameraDetection

IMAGE_W, IMAGE_H = 1920, 1080
PERSON_HEIGHT_CM = 175.0
PERSON_WIDTH_CM = 50.0


@dataclass
class SimCamera:
    camera_id: int
    K: np.ndarray
    R: np.ndarray  # world -> camera rotation
    t: np.ndarray  # world -> camera translation

    @classmethod
    def look_at(cls, camera_id: int, position, target, focal_px: float = 1100.0) -> "SimCamera":
        position = np.asarray(position, float)
        forward = np.asarray(target, float) - position
        forward /= np.linalg.norm(forward)
        right = np.cross(forward, [0.0, 0.0, 1.0])
        right /= np.linalg.norm(right)
        down = np.cross(forward, right)
        R = np.stack([right, down, forward])
        K = np.array([[focal_px, 0, IMAGE_W / 2], [0, focal_px, IMAGE_H / 2], [0, 0, 1.0]])
        return cls(camera_id, K, R, -R @ position)

    def project(self, world: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Project Nx3 world points. Returns (Nx2 pixels, N depths)."""
        cam = (self.R @ np.atleast_2d(world).T).T + self.t
        depth = cam[:, 2]
        px = (self.K @ cam.T).T
        return px[:, :2] / px[:, 2:3], depth

    def calibrate(self, rng: np.random.Generator, click_noise_px: float = 1.0) -> GroundPlaneMapper:
        """Fit an image->floor homography from a 6 m x 7 m grid of floor marks."""
        xs, ys = np.meshgrid(np.linspace(-50, 550, 7), np.linspace(-50, 650, 8))
        floor = np.stack([xs.ravel(), ys.ravel()], axis=1)
        px, _ = self.project(np.column_stack([floor, np.zeros(len(floor))]))
        px += rng.normal(0, click_noise_px, px.shape)
        return GroundPlaneMapper.estimate(px, floor)


SQUAD_CENTRE = (245.0, 280.0, 0.0)  # middle of the squad's ~4.5 m march lane


def corner_cameras(height_cm: float = 450.0, focal_px: float = 1100.0) -> list[SimCamera]:
    """Recommended layout: one camera at each corner of the drill area, on 4.5 m poles.

    Diagonal views look between ranks and files, so every cadet is seen by at
    least two cameras from very different angles.
    """
    corners = [(-450, -500), (950, -500), (-450, 1050), (950, 1050)]
    return [SimCamera.look_at(i, (x, y, height_cm), SQUAD_CENTRE, focal_px) for i, (x, y) in enumerate(corners)]


def front_flank_back_cameras(height_cm: float = 350.0, focal_px: float = 1100.0) -> list[SimCamera]:
    """Front, both flanks and back. Ranks and files hide each other in these views,
    so most cadets are seen by only one camera."""
    x, y = SQUAD_CENTRE[0], SQUAD_CENTRE[1]
    positions = [(x, y - 1180), (x - 1050, y), (x + 1050, y), (x, y + 1200)]
    return [SimCamera.look_at(i, (px, py, height_cm), SQUAD_CENTRE, focal_px) for i, (px, py) in enumerate(positions)]


default_cameras = corner_cameras


def formation(ranks: int = 2, files: int = 8, interval_cm: float = 70.0, rank_gap_cm: float = 100.0) -> np.ndarray:
    return np.array([[f * interval_cm, r * rank_gap_cm] for r in range(ranks) for f in range(files)], float)


def detect(
    cam: SimCamera,
    positions: np.ndarray,
    rng: np.random.Generator,
    hidden: set[int] = frozenset(),
    pixel_noise: float = 6.0,
    miss_rate: float = 0.08,
    clutter: int = 1,
) -> tuple[list[CameraDetection], list[int | None]]:
    """What a pose detector on this camera would report. Returns detections and their true cadet index."""
    n = len(positions)
    feet_px, depth = cam.project(np.column_stack([positions, np.zeros(n)]))
    head_px, _ = cam.project(np.column_stack([positions, np.full(n, PERSON_HEIGHT_CM)]))
    half_w = PERSON_WIDTH_CM / 2 * cam.K[0, 0] / np.maximum(depth, 1.0)

    dets: list[CameraDetection] = []
    truth: list[int | None] = []
    for i in range(n):
        if i in hidden or depth[i] <= 0 or rng.random() < miss_rate:
            continue
        x, y = feet_px[i]
        if not (0 <= x < IMAGE_W and 0 <= y < IMAGE_H):
            continue
        occluded = any(
            depth[j] < depth[i]
            and abs(feet_px[j, 0] - x) < half_w[j]
            and head_px[j, 1] <= y <= feet_px[j, 1] + 5
            for j in range(n)
            if j != i
        )
        if occluded:
            continue
        dets.append(CameraDetection(cam.camera_id, np.array([x, y]) + rng.normal(0, pixel_noise, 2), 0.8))
        truth.append(i)
    for _ in range(clutter):  # spectators / false positives seen by this camera only
        dets.append(CameraDetection(cam.camera_id, rng.uniform([0, 0], [IMAGE_W, IMAGE_H]), 0.4))
        truth.append(None)
    for k, d in enumerate(dets):
        d.index = k
    return dets, truth
