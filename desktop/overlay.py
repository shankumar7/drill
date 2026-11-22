"""Draw the skeleton on a camera frame, colouring body parts by rule result."""

from __future__ import annotations

import cv2
import numpy as np

from backend.pose.skeleton import BONES, MIN_CONFIDENCE, Pose

# Which joints each rule is about, so a failing rule lights up that body part.
RULE_JOINTS: dict[str, tuple[str, ...]] = {
    "heels_together": ("left_ankle", "right_ankle"),
    "feet_30_degrees": ("left_ankle", "right_ankle"),
    "heel_gap_12in": ("left_ankle", "right_ankle"),
    "toe_gap_18in": ("left_ankle", "right_ankle"),
    "left_knee_braced": ("left_knee",),
    "right_knee_braced": ("right_knee",),
    "left_arm_at_seam": ("left_wrist", "left_elbow"),
    "left_arm_hanging": ("left_elbow", "left_shoulder"),
    "right_arm_at_seam": ("right_wrist", "right_elbow"),
    "right_arm_hanging": ("right_elbow", "right_shoulder"),
    "body_upright": ("left_shoulder", "right_shoulder", "left_hip", "right_hip"),
    "no_side_lean": ("left_shoulder", "right_shoulder", "left_hip", "right_hip"),
    "neck_to_collar": ("nose", "left_ear", "right_ear"),
    "shoulders_level": ("left_shoulder", "right_shoulder"),
    "hands_behind_back": ("left_wrist", "right_wrist"),
    "hands_clasped_behind": ("left_wrist", "right_wrist"),
    "salute_right_hand": ("left_wrist", "left_elbow"),
    "salute_upper_arm_level": ("right_elbow", "right_shoulder"),
    "salute_hand_at_eyebrow": ("right_wrist",),
    "salute_forearm_angle": ("right_wrist", "right_elbow"),
}

GOOD = (60, 200, 90)  # BGR
WARN = (40, 170, 230)
BAD = (50, 50, 230)


def joint_colours(rule_statuses: dict[str, str]) -> dict[str, tuple[int, int, int]]:
    colours: dict[str, tuple[int, int, int]] = {}
    for rule_id, status in rule_statuses.items():
        colour = BAD if status == "fail" else WARN if status == "marginal" else None
        if colour is None:
            continue
        for joint in RULE_JOINTS.get(rule_id, ()):
            if colours.get(joint) != BAD:
                colours[joint] = colour
    return colours


def draw(image: np.ndarray, pose: Pose | None, rule_statuses: dict[str, str] | None = None, label: str = "") -> np.ndarray:
    out = image.copy()
    scale = max(1, int(round(max(out.shape[:2]) / 500)))
    if pose is not None:
        colours = joint_colours(rule_statuses or {})
        for a, b in BONES:
            if pose.has(a, b, min_conf=MIN_CONFIDENCE):
                colour = colours.get(a) or colours.get(b) or GOOD
                pa, pb = pose.xy(a).astype(int), pose.xy(b).astype(int)
                cv2.line(out, tuple(pa), tuple(pb), colour, 2 * scale, cv2.LINE_AA)
        for name in colours.keys() | {"left_ankle", "right_ankle", "left_knee", "right_knee", "left_wrist", "right_wrist"}:
            if pose.has(name):
                cv2.circle(out, tuple(pose.xy(name).astype(int)), 4 * scale, colours.get(name, GOOD), -1, cv2.LINE_AA)
    if label:
        cv2.rectangle(out, (0, 0), (len(label) * 11 * scale + 16, 28 * scale), (30, 35, 24), -1)
        cv2.putText(out, label, (8, 20 * scale), cv2.FONT_HERSHEY_SIMPLEX, 0.6 * scale, (235, 230, 215), scale, cv2.LINE_AA)
    return out
