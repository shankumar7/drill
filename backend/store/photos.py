"""Cadet photos from four sides, stored locally as JPEG files.

``<data>/cadets/<cadet_id>/front.jpg, left.jpg, right.jpg, back.jpg``. Photos
never leave this PC; deleting a cadet deletes their folder.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np

SIDES = ("front", "left", "right", "back")
SIDE_TITLES = {"front": "Front (face)", "left": "Left side", "right": "Right side", "back": "Back"}


def photo_dir(base: str | Path, cadet_id: int) -> Path:
    return Path(base) / "cadets" / str(int(cadet_id))


def save_photos(base: str | Path, cadet_id: int, photos: dict[str, np.ndarray]) -> Path:
    folder = photo_dir(base, cadet_id)
    folder.mkdir(parents=True, exist_ok=True)
    for side, image in photos.items():
        if side not in SIDES or image is None:
            continue
        ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            raise OSError(f"Cannot encode the {side} photo")
        tmp = folder / f"{side}.tmp.jpg"
        buf.tofile(str(tmp))  # tofile/fromfile also work with non-ASCII Windows paths
        tmp.replace(folder / f"{side}.jpg")
    return folder


def load_photos(base: str | Path, cadet_id: int) -> dict[str, np.ndarray]:
    folder = photo_dir(base, cadet_id)
    photos = {}
    for side in SIDES:
        path = folder / f"{side}.jpg"
        if path.exists():
            image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is not None:
                photos[side] = image
    return photos


def photo_count(base: str | Path, cadet_id: int) -> int:
    folder = photo_dir(base, cadet_id)
    return sum((folder / f"{s}.jpg").exists() for s in SIDES)


def delete_photos(base: str | Path, cadet_id: int) -> None:
    folder = photo_dir(base, cadet_id)
    if folder.is_dir():
        shutil.rmtree(folder)


def thumbnail_jpeg(image: np.ndarray, size: int = 256) -> bytes:
    """Small JPEG for the database's ``photo`` column (used in lists and reports)."""
    h, w = image.shape[:2]
    scale = size / max(h, w)
    small = cv2.resize(image, (max(1, int(w * scale)), max(1, int(h * scale)))) if scale < 1 else image
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return buf.tobytes() if ok else b""
