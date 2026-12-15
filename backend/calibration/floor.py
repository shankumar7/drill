"""Floor calibration from four marks of a measured rectangle.

Put four markers (cones, tape crosses) at the corners of a rectangle on the
parade ground, e.g. 6 m wide (along the ranks) and 4 m deep. In every
camera's image, click them in this order:

    1. front-right   (0, 0)
    2. front-left    (width, 0)
    3. rear-left     (width, depth)
    4. rear-right    (0, depth)

"Front" is the side the squad faces; "right" is the right marker's end. These
floor coordinates match the tracker's roll call (R1-F1 = front rank, right).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from backend.calibration.ground_plane import GroundPlaneMapper

MARK_NAMES = ("front-right", "front-left", "rear-left", "rear-right")


def rectangle_floor_points(width_cm: float, depth_cm: float) -> np.ndarray:
    return np.array([[0.0, 0.0], [width_cm, 0.0], [width_cm, depth_cm], [0.0, depth_cm]])


@dataclass
class Calibration:
    camera: str
    mapper: GroundPlaneMapper
    error_cm: float  # reprojection error of the clicked marks

    def save(self, folder: str | Path) -> Path:
        path = Path(folder) / f"{self.camera}.yaml"
        self.mapper.save(path)
        return path


def calibrate(camera: str, image_points, floor_points, width: int | None = None, height: int | None = None,
              rotation: int = 0, mirror: bool = False) -> Calibration:
    image_points = np.asarray(image_points, dtype=float)
    floor_points = np.asarray(floor_points, dtype=float)
    if len(image_points) < 4 or len(image_points) != len(floor_points):
        raise ValueError("Need at least four matching image and floor points")
    d1, d2 = image_points[2] - image_points[0], image_points[3] - image_points[1]
    area = 0.5 * abs(d1[0] * d2[1] - d1[1] * d2[0])  # quadrilateral area from its diagonals
    if area < 100:
        raise ValueError("The clicked points are too close together or in a line")
    mapper = GroundPlaneMapper.estimate(image_points, floor_points)
    mapper.width, mapper.height = width, height
    mapper.rotation, mapper.mirror = rotation, mirror
    error = float(np.max(np.linalg.norm(mapper.transform_points(image_points) - floor_points, axis=1)))
    return Calibration(camera, mapper, error)


def calibrate_rectangle(camera: str, image_points, width_cm: float, depth_cm: float) -> Calibration:
    if width_cm <= 0 or depth_cm <= 0:
        raise ValueError("Width and depth must be positive")
    return calibrate(camera, image_points, rectangle_floor_points(width_cm, depth_cm))
