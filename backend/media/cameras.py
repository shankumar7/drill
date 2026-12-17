"""Finding cameras and assigning them roles (front and side).

A role is what the operator calls a camera; the device is what the computer
calls it (USB index ``0``, ``1``, … or a stream URL such as ``rtsp://…`` or a
phone IP-webcam ``http://…/video``). Roles can be swapped at any time without
re-cabling: the pose model reads which way a cadet faces from the pose itself,
so a mislabelled camera never corrupts the measurements, but the labels in
reports, the squad calibration and the live tiles follow the roles.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

ROLES = ("front", "side")  # the two-camera setup: facing the cadet, and on the cadet's right
ROTATIONS = (0, 90, 180, 270)


def parse_device(device: str) -> int | str:
    device = device.strip()
    return int(device) if device.isdigit() else device


# every place that opens a camera asks for the same size, so live pictures match the calibration
# (and the placement plan, which assumes 16:9). A camera that cannot do it gives its nearest size.
CAPTURE_SIZE = (1280, 720)


def request_capture_size(cap: cv2.VideoCapture) -> None:
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # uncompressed 720p is too slow over USB 2
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAPTURE_SIZE[0])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAPTURE_SIZE[1])


# Fixed focus. Autofocus hunting (the MX Brio refocuses when a cadet moves or the light
# changes) blurs the feet for a moment and shifts the picture slightly, so live
# measurements and the floor calibration are taken with the focus locked.
# Logitech cameras take 0-255 in steps of 5; 0 is the far end, which suits a cadet
# 3-5 m away. Settings -> Cameras can change it (Settings.apply calls set_focus).
FOCUS = {"lock": True, "value": 0}


def set_focus(lock: bool, value: int) -> None:
    FOCUS["lock"] = bool(lock)
    FOCUS["value"] = int(min(max(value, 0), 255)) // 5 * 5


def lock_focus(cap: cv2.VideoCapture) -> bool:
    """Switch autofocus off and set the fixed focus. False if the camera ignores it."""
    if not FOCUS["lock"]:
        cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)
        return True
    off = cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
    focused = cap.set(cv2.CAP_PROP_FOCUS, FOCUS["value"])
    return bool(off and focused)


def open_capture(device: int | str) -> cv2.VideoCapture:
    if isinstance(device, int):
        cap = cv2.VideoCapture(device, cv2.CAP_DSHOW)  # Windows DirectShow: fast start, no MSMF delay
        if cap.isOpened():
            request_capture_size(cap)
            if not lock_focus(cap):
                import logging

                logging.getLogger("drilleval").info("Camera %s did not accept a fixed focus", device)
            return cap
    return cv2.VideoCapture(device)


def orient(image: np.ndarray, rotation: int = 0, mirror: bool = False) -> np.ndarray:
    """Apply a camera's rotation (clockwise degrees) and mirroring."""
    if rotation == 90:
        image = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    elif rotation == 180:
        image = cv2.rotate(image, cv2.ROTATE_180)
    elif rotation == 270:
        image = cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if mirror:
        image = cv2.flip(image, 1)
    return image


@dataclass
class CameraInfo:
    device: str
    width: int
    height: int
    snapshot: np.ndarray | None


def probe(device: int | str) -> CameraInfo | None:
    """Open a device, read one frame, close it. None if it does not work."""
    cap = open_capture(device)
    try:
        if not cap.isOpened():
            return None
        ok, frame = cap.read()
        if not ok or frame is None:
            return None
        return CameraInfo(str(device), frame.shape[1], frame.shape[0], frame)
    finally:
        cap.release()


def detect_usb_cameras(max_index: int = 6) -> list[CameraInfo]:
    """USB cameras at indices 0..max_index-1 that deliver a frame."""
    found = []
    for index in range(max_index):
        info = probe(index)
        if info is not None:
            found.append(info)
    return found


def validate_roles(assignment: dict[str, str]) -> list[str]:
    """Problems with a role -> device assignment (empty list = fine)."""
    problems = []
    used: dict[str, str] = {}
    for role, device in assignment.items():
        device = device.strip()
        if not device:
            continue
        if role not in ROLES:
            problems.append(f"Unknown role '{role}'")
        if device in used:
            problems.append(f"Device {device} is assigned to both {used[device]} and {role}")
        used[device] = role
    if not used:
        problems.append("No camera is assigned to any role")
    return problems
