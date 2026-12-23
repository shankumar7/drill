from pathlib import Path

import cv2
import numpy as np
import yaml


class GroundPlaneMapper:
    def __init__(
        self,
        homography: np.ndarray | None = None,
        width: int | None = None,
        height: int | None = None,
        rotation: int = 0,
        mirror: bool = False,
    ) -> None:
        self.homography = homography
        self.width = width
        self.height = height
        self.rotation = rotation
        self.mirror = mirror

    @property
    def is_ready(self) -> bool:
        return self.homography is not None

    @classmethod
    def load(cls, path: str | Path) -> "GroundPlaneMapper":
        file_path = Path(path)
        if not file_path.exists():
            return cls()
        with file_path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        matrix = np.asarray(data["homography"], dtype=float) if "homography" in data else None
        return cls(
            matrix,
            width=data.get("width"),
            height=data.get("height"),
            rotation=int(data.get("rotation", 0)),
            mirror=bool(data.get("mirror", False)),
        )

    @staticmethod
    def estimate(image_points: np.ndarray, floor_points: np.ndarray) -> "GroundPlaneMapper":
        homography, _ = cv2.findHomography(image_points.astype(np.float32), floor_points.astype(np.float32))
        if homography is None:
            raise RuntimeError("Unable to estimate floor homography from provided points.")
        return GroundPlaneMapper(homography)

    def save(self, path: str | Path) -> None:
        if self.homography is None:
            raise RuntimeError("Cannot save an empty homography.")
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "homography": self.homography.tolist(),
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "mirror": self.mirror,
        }
        # written beside it and then swapped in: a failed save must leave the working file as it was
        part = file_path.with_name(file_path.name + ".part")
        try:
            with part.open("w", encoding="utf-8") as handle:
                yaml.safe_dump(data, handle)
            part.replace(file_path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    def matches_geometry(self, shape: tuple[int, ...]) -> bool:
        """False when a picture is not the size that was calibrated (unknown for old files)."""
        if self.width is None or self.height is None:
            return True
        return (shape[1], shape[0]) == (self.width, self.height)

    def problem(self, rotation: int = 0, mirror: bool = False) -> str | None:
        """Why this calibration should not be trusted with the camera's current settings."""
        if self.width is None:
            return "calibration is from an older version, calibrate again"
        if (self.rotation, self.mirror) != (rotation, mirror):
            return "rotation or mirror changed since calibration, calibrate again"
        return None

    def transform_points(self, points: np.ndarray) -> np.ndarray:
        if self.homography is None:
            raise RuntimeError("Ground-plane mapper is not calibrated.")
        points = points.astype(np.float32).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(points, self.homography).reshape(-1, 2)
