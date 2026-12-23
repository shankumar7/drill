"""Measure a standing person's height with floor-calibrated cameras.

The floor calibration (image -> floor centimetres) plus the lens's field of view fix where each
camera is in space (PnP on floor points). The top of the head then lies on the camera ray through
its pixel; the height is where that ray passes over the spot between the heels. Each calibrated
camera measures on its own and the median of all of them is reported.
"""

from __future__ import annotations

from collections import deque

import cv2
import numpy as np

from backend.calibration.ground_plane import GroundPlaneMapper
from backend.pose.skeleton import Pose

MIN_SAMPLES = 15
MIN_CONF = 0.5
STRAIGHT_KNEE_DEG = 162.0
PLAUSIBLE_CM = (120.0, 220.0)


def intrinsics(width: int, height: int, hfov_deg: float, rotation: int = 0) -> np.ndarray:
    """``width``/``height`` are of the picture as used (already rotated); ``hfov_deg`` is the lens's
    field of view along the sensor's long side, which a quarter turn puts upright."""
    sensor_width = height if rotation in (90, 270) else width
    f = (sensor_width / 2.0) / np.tan(np.radians(hfov_deg) / 2.0)
    return np.array([[f, 0, width / 2.0], [0, f, height / 2.0], [0, 0, 1.0]])


class CameraGeometry:
    """Where one calibrated camera is, in floor coordinates."""

    def __init__(self, mapper: GroundPlaneMapper, width: int, height: int, hfov_deg: float, around_xy) -> None:
        self.mapper = mapper
        self.k = intrinsics(width, height, hfov_deg, getattr(mapper, "rotation", 0) or 0)
        grid = np.array([[x, y] for x in np.linspace(-100, 100, 5) for y in np.linspace(-100, 100, 5)]) + around_xy
        image = cv2.perspectiveTransform(grid[None].astype(np.float64), np.linalg.inv(mapper.homography))[0]
        floor = np.column_stack([grid, np.zeros(len(grid))])
        ok, rvec, tvec = cv2.solvePnP(floor, image, self.k, None, flags=cv2.SOLVEPNP_IPPE)
        if not ok:
            raise ValueError("camera position could not be solved from the calibration")
        rot = cv2.Rodrigues(rvec)[0]
        self.centre = -rot.T @ tvec.ravel()
        self.up = float(np.sign(self.centre[2]) or 1.0)  # which way the floor frame's z points to the sky
        self.projection = self.k @ np.column_stack([rot, tvec.ravel()])

    @property
    def height_cm(self) -> float:
        return abs(float(self.centre[2]))

    def distance_to(self, xy) -> float:
        return float(np.linalg.norm(self.centre[:2] - np.asarray(xy, float)))

    def height_of(self, head_px, foot_px) -> float:
        """Height of the point seen at ``head_px`` above the floor point seen at ``foot_px``."""
        x, y = self.mapper.transform_points(np.array([foot_px], dtype=float))[0]
        base = self.projection @ [x, y, 0.0, 1.0]
        rise = self.projection[:, 2] * self.up
        u, v = head_px
        a = np.array([rise[0] - u * rise[2], rise[1] - v * rise[2]])
        b = np.array([u * base[2] - base[0], v * base[2] - base[1]])
        return float(a @ b / (a @ a))


def _knee_deg(pose: Pose, side: str) -> float | None:
    names = (f"{side}_hip", f"{side}_knee", f"{side}_ankle")
    if not pose.has(*names, min_conf=MIN_CONF):
        return None
    hip, knee, ankle = (pose.xy(n) for n in names)
    a, b = hip - knee, ankle - knee
    cos = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    return float(np.degrees(np.arccos(np.clip(cos, -1, 1))))


def head_and_feet(pose: Pose, shape: tuple[int, ...]) -> tuple[np.ndarray, np.ndarray] | None:
    """(top of head, floor contact) pixels when the person stands upright and fully in view."""
    if pose.schema != "halpe26" or not pose.has("head", min_conf=MIN_CONF):
        return None
    knees = [k for side in ("left", "right") if (k := _knee_deg(pose, side)) is not None]
    if not knees or min(knees) < STRAIGHT_KNEE_DEG:
        return None
    height, width = shape[:2]
    for names in (("left_heel", "right_heel"), ("left_ankle", "right_ankle")):
        if pose.has(*names, min_conf=MIN_CONF):
            if not all(0 <= pose.xy(n)[0] < width and pose.xy(n)[1] <= height - 3 for n in names):
                return None  # a foot is cut off by the picture edge: its position is a guess
            foot = pose.mid(*names)
            break
    else:
        return None
    head = pose.xy("head")
    if head[1] < 3 or not 0 <= head[0] < width:
        return None  # cut off by the picture edge
    return head, foot


class HeightEstimator:
    def __init__(self, mappers: dict[str, GroundPlaneMapper], hfov_deg: float = 70.0) -> None:
        self.mappers = {k: m for k, m in mappers.items() if m.is_ready}
        self.hfov = hfov_deg
        self.cameras: dict[str, CameraGeometry] = {}
        self.samples: dict[str, deque] = {}

    def reset(self) -> None:
        self.samples = {}

    def add(self, view: str, pose: Pose, shape: tuple[int, ...]) -> None:
        mapper = self.mappers.get(view)
        if mapper is not None and not mapper.matches_geometry(shape):
            return
        points = head_and_feet(pose, shape) if mapper is not None else None
        if points is None:
            return
        head, foot = points
        try:
            camera = self.cameras.get(view)
            if camera is None:
                around = mapper.transform_points(np.array([foot]))[0]
                camera = self.cameras[view] = CameraGeometry(mapper, shape[1], shape[0], self.hfov, around)
            value = camera.height_of(head, foot)
        except (ValueError, cv2.error, np.linalg.LinAlgError):
            return
        if PLAUSIBLE_CM[0] <= value <= PLAUSIBLE_CM[1]:
            self.samples.setdefault(view, deque(maxlen=200)).append(value)

    def per_camera(self) -> dict[str, float]:
        return {v: float(np.median(s)) for v, s in self.samples.items() if len(s) >= MIN_SAMPLES}

    def height_cm(self) -> float | None:
        values = list(self.per_camera().values())
        return float(np.median(values)) if values else None
