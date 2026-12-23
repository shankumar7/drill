"""Geometric features of a pose, in degrees and centimetres.

Each frame is first classified by which way the cadet faces *this camera*
(front, back or profile), from the pose itself, not from the camera's label: a
cadet who has turned is still measured with the right view.

Pixel lengths are converted to centimetres using the cadet's stature
(``height_cm``, from the roster). With floor-calibrated cameras the floor
homography gives exact units; for single-camera clips this body-scale
conversion is approximate (about ±10%), and is reported as such.
"""

from __future__ import annotations

import math
from enum import Enum

import numpy as np

from backend.pose.skeleton import Pose

DEFAULT_HEIGHT_CM = 172.0
# Heel-to-big-toe keypoint distance as a fraction of standing height. Measured with
# the side camera on the shared footage (Savdhan, Vishram, Aaram Se: 0.11-0.13); used
# when no side camera sees the cadet's feet (see ``profile_foot_ratio``).
FOOT_LENGTH_RATIO = 0.125


class Facing(str, Enum):
    FRONT = "front"  # cadet faces the camera
    BACK = "back"  # cadet's back to the camera
    PROFILE = "profile"  # side-on
    UNKNOWN = "unknown"


def facing(p: Pose) -> Facing:
    if not p.has("left_shoulder", "right_shoulder", "left_hip", "right_hip"):
        return Facing.UNKNOWN
    shoulder_w = np.linalg.norm(p.xy("left_shoulder") - p.xy("right_shoulder"))
    torso = np.linalg.norm(p.mid("left_shoulder", "right_shoulder") - p.mid("left_hip", "right_hip"))
    if torso < 1:
        return Facing.UNKNOWN
    if shoulder_w / torso < 0.45:
        return Facing.PROFILE
    # Facing the camera: the person's left shoulder appears on the image's right.
    # Not from the face: the pose model is just as sure of a face seen from behind.
    return Facing.FRONT if p.xy("left_shoulder")[0] > p.xy("right_shoulder")[0] else Facing.BACK


def _angle(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    """Angle ABC in degrees."""
    v1, v2 = a - b, c - b
    n = np.linalg.norm(v1) * np.linalg.norm(v2)
    if n == 0:
        return float("nan")
    return math.degrees(math.acos(float(np.clip(np.dot(v1, v2) / n, -1.0, 1.0))))


def _tilt(a: np.ndarray, b: np.ndarray) -> float:
    """Angle of line a->b from horizontal, degrees in [0, 90]."""
    d = b - a
    return abs(math.degrees(math.atan2(abs(d[1]), abs(d[0]) + 1e-9)))


def _from_vertical(lower: np.ndarray, upper: np.ndarray) -> float:
    d = upper - lower
    return abs(math.degrees(math.atan2(abs(d[0]), abs(d[1]) + 1e-9)))


def profile_foot_ratio(poses: list[Pose], min_samples: int = 10) -> float | None:
    """This cadet's foot length (heel to big toe) as a fraction of height, measured
    where it is not foreshortened: by a camera that sees the cadet from the side."""
    ratios = []
    for p in poses:
        if p.height_px <= 0 or facing(p) != Facing.PROFILE:
            continue
        for side in ("left", "right"):
            if p.has(f"{side}_heel", f"{side}_big_toe"):
                ratios.append(float(np.linalg.norm(p.xy(f"{side}_big_toe") - p.xy(f"{side}_heel"))) / p.height_px)
    if len(ratios) < min_samples:
        return None
    return float(np.clip(np.median(ratios), 0.09, 0.17))


# Seen side on, the far foot stands up to 7 cm higher in the picture; more than this and a foot is off the ground.
SIDE_LIFT_CM = 13.0


def compute(p: Pose, height_cm: float = DEFAULT_HEIGHT_CM, foot_ratio: float | None = None) -> dict[str, float]:
    """All features measurable from this pose. Missing joints -> feature absent."""
    f: dict[str, float] = {}
    view = facing(p)
    height = p.height_px
    cm = height_cm / height if height > 0 else float("nan")

    for side in ("left", "right"):
        s, e, w = f"{side}_shoulder", f"{side}_elbow", f"{side}_wrist"
        h, k, a = f"{side}_hip", f"{side}_knee", f"{side}_ankle"
        if p.has(s, e, w):
            f[f"{side}_elbow_angle"] = _angle(p.xy(s), p.xy(e), p.xy(w))
        if p.has(h, k, a) and view == Facing.PROFILE:
            f[f"{side}_knee_angle"] = _angle(p.xy(h), p.xy(k), p.xy(a))
        if p.has(s, e) and view in (Facing.FRONT, Facing.BACK):
            # upper arm elevation: 0 = hanging down, 90 = horizontal
            v = p.xy(e) - p.xy(s)
            n = np.linalg.norm(v)
            if n > 0:
                f[f"{side}_upper_arm_elevation_deg"] = math.degrees(math.acos(float(np.clip(v[1] / n, -1.0, 1.0))))
        if p.has(w, h):
            if view in (Facing.FRONT, Facing.BACK):
                f[f"{side}_wrist_to_hip_lateral_cm"] = abs(p.xy(w)[0] - p.xy(h)[0]) * cm
            f[f"{side}_wrist_below_hip_cm"] = (p.xy(w)[1] - p.xy(h)[1]) * cm

    if view in (Facing.FRONT, Facing.BACK):
        if p.has("left_ankle", "right_ankle"):
            f["ankle_gap_cm"] = abs(p.xy("left_ankle")[0] - p.xy("right_ankle")[0]) * cm
            f["feet_level_cm"] = abs(p.xy("left_ankle")[1] - p.xy("right_ankle")[1]) * cm
        if p.has("left_heel", "right_heel"):
            f["heel_gap_cm"] = abs(p.xy("left_heel")[0] - p.xy("right_heel")[0]) * cm
        elif p.schema == "coco17" and "ankle_gap_cm" in f:  # a model without heel points: ankles are the next best
            f["heel_gap_cm"] = f["ankle_gap_cm"]
        if p.has("left_big_toe", "right_big_toe"):
            f["toe_gap_cm"] = abs(p.xy("left_big_toe")[0] - p.xy("right_big_toe")[0]) * cm
        if p.has("left_knee", "right_knee"):
            f["knee_gap_cm"] = abs(p.xy("left_knee")[0] - p.xy("right_knee")[0]) * cm
        if p.has("left_shoulder", "right_shoulder"):
            f["shoulder_tilt_deg"] = _tilt(p.xy("left_shoulder"), p.xy("right_shoulder"))
        if p.has("left_shoulder", "right_shoulder", "left_hip", "right_hip"):
            f["trunk_side_lean_deg"] = _from_vertical(p.mid("left_hip", "right_hip"), p.mid("left_shoulder", "right_shoulder"))
        if p.has("left_wrist", "right_wrist"):
            f["wrist_gap_cm"] = float(np.linalg.norm(p.xy("left_wrist") - p.xy("right_wrist"))) * cm
            if view == Facing.FRONT and p.has("left_hip", "right_hip"):
                hips = p.mid("left_hip", "right_hip")
                out, up = (
                    float(np.mean([abs(p.xy(f"{s}_wrist")[0] - hips[0]) - abs(p.xy(f"{s}_hip")[0] - hips[0]) for s in ("left", "right")])) * cm,
                    float(np.mean([p.xy(f"{s}_hip")[1] - p.xy(f"{s}_wrist")[1] for s in ("left", "right")])) * cm,
                )
                if out < 3 and up >= 5:  # drawn up and in: behind the back
                    f["hands_behind_front_cm"] = up
                elif out > 8:  # plainly outside the hips: at his sides
                    f["hands_behind_front_cm"] = min(up, 0.0)
            if view == Facing.BACK and p.has("left_hip", "right_hip"):
                # Seen from behind, hands clasped at the small of the back: wrists
                # together, on the spine, at belt height.
                hips = p.mid("left_hip", "right_hip")
                wrists = p.mid("left_wrist", "right_wrist")
                spread = float(np.linalg.norm(p.xy("left_wrist") - p.xy("right_wrist")))
                # the small of the back is from the hip joints up to about 25 cm above them
                above = (hips[1] - wrists[1]) * cm
                off_height = max(0.0, -5.0 - above, above - 25.0)
                f["hands_clasped_behind_cm"] = (spread + abs(wrists[0] - hips[0])) * cm + off_height

    if view == Facing.PROFILE:
        if p.has("left_ankle", "right_ankle"):
            across, up = np.abs(p.xy("left_ankle") - p.xy("right_ankle")) * cm
            # a foot in the air is not brought in either
            f["feet_apart_side_cm"] = max(across, 2 * up if up > SIDE_LIFT_CM else 0.0)
        side = "left" if p.conf("left_hip") >= p.conf("right_hip") else "right"
        s, h, a = f"{side}_shoulder", f"{side}_hip", f"{side}_ankle"
        if p.has(s, h):
            f["trunk_lean_deg"] = _from_vertical(p.xy(h), p.xy(s))
        if p.has(s, h, a):
            f["body_line_deg"] = _from_vertical(p.xy(a), p.xy(s))
        ear = f"{side}_ear"
        if p.has(ear, s):
            # head carried forward of the shoulder ("gardan collar ke sath mili hui")
            f["head_forward_cm"] = abs(p.xy(ear)[0] - p.xy(s)[0]) * cm
        if p.has("left_wrist", "right_wrist", h) and p.has(s):
            # hands behind the back: wrists behind the hip line, opposite the face
            facing_dir = np.sign(p.xy("nose")[0] - p.xy(s)[0]) if p.has("nose") else 0.0
            if facing_dir:
                behind = [(p.xy(h)[0] - p.xy(w)[0]) * facing_dir * cm for w in ("left_wrist", "right_wrist")]
                f["wrists_behind_hip_cm"] = float(min(behind))
                f["wrists_ahead_of_hip_cm"] = -float(max(behind))  # above 0: both hands are in front of him

    # Head turned away from where the body faces, towards the cadet's right (+) or left (-).
    # From the order of the shoulders, so it is right from in front and from behind.
    if p.has("left_shoulder", "right_shoulder", "left_hip", "right_hip") and p.conf("nose") > 0.5:
        across = p.xy("left_shoulder")[0] - p.xy("right_shoulder")[0]
        shoulders = p.mid("left_shoulder", "right_shoulder")
        if abs(across) > 0.45 * np.linalg.norm(shoulders - p.mid("left_hip", "right_hip")):
            f["head_turn_right_cm"] = -(p.xy("nose")[0] - shoulders[0]) * np.sign(across) * cm

    if p.has("right_wrist", "right_eye"):
        f["right_wrist_to_eye_cm"] = float(np.linalg.norm(p.xy("right_wrist") - p.xy("right_eye"))) * cm
    for side in ("left", "right"):
        if p.has(f"{side}_wrist", f"{side}_shoulder"):
            f[f"{side}_wrist_above_shoulder_cm"] = (p.xy(f"{side}_shoulder")[1] - p.xy(f"{side}_wrist")[1]) * cm

    if p.has("left_heel", "left_big_toe", "right_heel", "right_big_toe") and view == Facing.FRONT:
        lf = p.xy("left_big_toe") - p.xy("left_heel")
        rf = p.xy("right_big_toe") - p.xy("right_heel")
        if p.height_px > 0:
            # Seen from the front, feet point roughly at the camera and are heavily
            # foreshortened (a foot looks ~7% of body height instead of ~15%), so the
            # angle between the two feet *in the image* is far too wide: a correct 30°
            # "V" shows as 50-60°. The sideways part of each foot is not foreshortened,
            # though: it is foot length × sin(turn-out). With foot length taken from
            # the side camera (or the cadet's height), each foot's turn-out is asin(sideways / length), and
            # the angle between the feet is the sum (toes turned in counts negative).
            foot_px = (foot_ratio or FOOT_LENGTH_RATIO) * p.height_px
            out_left = float(np.clip(lf[0] / foot_px, -1.0, 1.0))  # cadet's left = image right
            out_right = float(np.clip(-rf[0] / foot_px, -1.0, 1.0))
            f["feet_angle_deg"] = math.degrees(math.asin(out_left) + math.asin(out_right))

    return {k: float(v) for k, v in f.items() if np.isfinite(v)}
