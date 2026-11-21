"""Load a recorded take (one cadet, several camera views) into observations.

Layout: ``<take>/{front,side,back}.mp4`` (any subset). Views are aligned on
audio, pose is estimated per frame (cached), and in every view the main
subject (the person tracked longest and largest) is kept, so bystanders and
instructors walking through the frame are ignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from backend.drill.evaluator import Observation
from backend.drill.rules import Position
from backend.media.audio_sync import align_views
from backend.pose.estimators import PoseCache, PoseEstimator, poses_for_video
from backend.pose.skeleton import Pose

VIEW_NAMES = ("front", "side", "back")

# Dataset folder name -> position held in that take.
EXPECTED_POSITION = {
    "savdhan": Position.SAVDHAN,
    "vishram": Position.VISHRAM,
    "aaram_se": Position.AARAM_SE,
    "samne_salute": Position.SALUTE,
    "dayne_salute": Position.SALUTE,
    "bayne_salute": Position.SALUTE,
}


@dataclass
class Take:
    path: Path
    videos: dict[str, Path]
    offsets: dict[str, float]
    fps: dict[str, float]
    observations: list[Observation]

    @property
    def expected(self) -> Position | None:
        return EXPECTED_POSITION.get(self.path.parent.name.lower())


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def main_subject(frames: dict[int, list[Pose]]) -> dict[int, Pose]:
    """Follow every person with IoU tracking and return the dominant one per frame."""
    tracks: list[dict[int, Pose]] = []
    last: list[np.ndarray] = []
    for index in sorted(frames):
        used = set()
        for pose in sorted(frames[index], key=lambda p: -p.score):
            best, best_iou = None, 0.3
            for t, box in enumerate(last):
                if t in used:
                    continue
                iou = _iou(box, pose.bbox)
                if iou > best_iou:
                    best, best_iou = t, iou
            if best is None:
                tracks.append({index: pose})
                last.append(pose.bbox)
                used.add(len(tracks) - 1)
            else:
                tracks[best][index] = pose
                last[best] = pose.bbox
                used.add(best)
    if not tracks:
        return {}
    # dominance = frames seen x median height (the cadet is near and always there)
    return max(tracks, key=lambda tr: len(tr) * np.median([p.bbox[3] - p.bbox[1] for p in tr.values()]))


def load_take(path: str | Path, estimator: PoseEstimator, cache: PoseCache | None = None, progress=None) -> Take:
    path = Path(path)
    videos = {v: path / f"{v}.mp4" for v in VIEW_NAMES if (path / f"{v}.mp4").exists()}
    if not videos:
        raise FileNotFoundError(f"No front/side/back videos in {path}")
    sync = align_views(videos) if len(videos) > 1 else {v: None for v in videos}
    offsets = {v: (s.offset if s is not None and s.confidence >= 1.2 else 0.0) for v, s in sync.items()}
    fps, observations = {}, []
    for view, video in videos.items():
        cap = cv2.VideoCapture(str(video))
        fps[view] = cap.get(cv2.CAP_PROP_FPS) or 30.0
        cap.release()
        frames = poses_for_video(video, estimator, cache, progress=(lambda i, n, v=view: progress(v, i, n)) if progress else None)
        for index, pose in main_subject(frames).items():
            observations.append(Observation(index / fps[view] + offsets[view], view, pose))
    observations.sort(key=lambda o: o.t)
    return Take(path, videos, offsets, fps, observations)
