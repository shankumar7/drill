"""Load a recorded take (one cadet, several camera views) into observations.

Layout: ``<take>/{front,side,back}.mp4`` (any subset). Views are aligned on
audio, pose is estimated per frame (cached), and in every view the main
subject (the person tracked longest and largest) is kept, so bystanders and
instructors walking through the frame are ignored.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import json
import warnings

import cv2
import numpy as np

from backend.drill.evaluator import Observation
from backend.drill.features import facing
from backend.drill.rules import Position
from backend.media.audio_sync import align_views
from backend.pose.estimators import PoseCache, PoseEstimator, poses_for_video
from backend.pose.skeleton import Pose

VIEW_NAMES = ("front", "side", "back", "corner")

# Dataset folder name -> position held in that take.
EXPECTED_POSITION = {
    "savdhan": Position.SAVDHAN,
    "vishram": Position.VISHRAM,
    "aaram_se": Position.AARAM_SE,
    "samne_salute": Position.SALUTE,
    "dayne_salute": Position.SALUTE_RIGHT,
    "bayne_salute": Position.SALUTE_LEFT,
    "dayne_mudh": Position.TURN_RIGHT,
    "bayne_mudh": Position.TURN_LEFT,
    "piche_mudh": Position.ABOUT_TURN,
    "tham": Position.THAM,
    "tezz_chal": Position.TEJ_CHAAL,
    "dheere_chal": Position.DHIRE_CHAAL,
}


@dataclass
class Take:
    path: Path
    videos: dict[str, Path]
    offsets: dict[str, float]
    fps: dict[str, float]
    observations: list[Observation]
    aligned: dict[str, bool] = None  # False: audio too unclear, view assumed to start with the others

    @property
    def expected(self) -> Position | None:
        return EXPECTED_POSITION.get(self.path.parent.name.lower())


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _centre(box: np.ndarray) -> np.ndarray:
    return np.array([(box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0])


def _same_joints(a: Pose, b: Pose) -> bool:
    """True when two detections put their shared confident joints in the same places."""
    both = (a.keypoints[:, 2] > 0.3) & (b.keypoints[:, 2] > 0.3)
    if both.sum() < 3:
        return True  # too little to tell apart: treat a box inside a box as a duplicate
    gap = np.median(np.linalg.norm(a.keypoints[both, :2] - b.keypoints[both, :2], axis=1))
    return gap < 0.15 * max(b.bbox[3] - b.bbox[1], 1.0)


def _dedupe(poses: list[Pose]) -> list[Pose]:
    """Drop duplicate detections of one person.

    A duplicate is a box mostly inside a better one *whose joints coincide with
    it* (the model sometimes adds a partial upper-body box for the same person).
    A cadet standing behind another can also appear mostly inside the front
    cadet's box, but their joints are elsewhere, so they are kept.
    """
    kept: list[Pose] = []
    for pose in sorted(poses, key=lambda p: -p.score):
        b = pose.bbox
        area = max((b[2] - b[0]) * (b[3] - b[1]), 1.0)
        duplicate = False
        for k in kept:
            x1, y1 = max(b[0], k.bbox[0]), max(b[1], k.bbox[1])
            x2, y2 = min(b[2], k.bbox[2]), min(b[3], k.bbox[3])
            inside = max(0.0, x2 - x1) * max(0.0, y2 - y1) / area > 0.6
            if inside and _same_joints(pose, k):
                duplicate = True
                break
        if not duplicate:
            kept.append(pose)
    return kept


MAX_SIZE_CHANGE = 1.6


def _match_cost(box: np.ndarray, pose: Pose) -> float:
    """0 = same place; 1 or more = not the same person."""
    height, his = max(box[3] - box[1], 1.0), max(pose.bbox[3] - pose.bbox[1], 1.0)
    if max(height, his) > MAX_SIZE_CHANGE * min(height, his):
        return 1.0  # walking past someone sitting or further away: same spot in the picture, another person
    centre_shift = np.linalg.norm(_centre(box) - _centre(pose.bbox)) / height
    return min(1.0 - _iou(box, pose.bbox), centre_shift / 0.25)


def follow_subject(poses: list[Pose], last_bbox: np.ndarray | None) -> Pose | None:
    """Live mode: the pose continuing the subject seen at ``last_bbox``.

    With no previous subject, the largest (nearest) person is taken. A person
    walking past is never swapped in while the subject is still visible.
    """
    poses = _dedupe(poses)
    if not poses:
        return None
    if last_bbox is None:
        return max(poses, key=lambda p: p.bbox[3] - p.bbox[1])
    best = min(poses, key=lambda p: _match_cost(last_bbox, p))
    return best if _match_cost(last_bbox, best) < 1.0 else None


MIN_PERSON_SCORE = 0.45  # below this the model sees people in tree trunks and railings
BESIDE_FRAMES = 90  # ~2-3 s
TRACK_LOST_FRAMES = 30  # ~1 s: someone standing where the cadet was a while ago is not the cadet


def cut_off(pose: Pose, width: int) -> bool:
    """Only a thin strip of this person is still in the picture. He cannot be judged, and as a cadet
    walks out his strip shrinks onto whoever stands at the edge, who would then be taken for him."""
    x0, y0, x1, y1 = pose.bbox
    return bool((x0 <= 2 or x1 >= width - 2) and min(x1, width) - max(x0, 0) < 0.25 * (y1 - y0))


def _beside_subject(track: dict[int, Pose], subject: dict[int, Pose], frames: dict[int, list[Pose]]) -> bool:
    """Was this person already in the picture next to the subject, just before the track begins?
    Then he is a bystander, not the subject coming back, however faintly he was seen."""
    start = min(track)
    seen = 0
    for index in range(start - BESIDE_FRAMES, start):
        him = subject.get(index)
        if him is None:
            continue
        others = [p for p in frames.get(index, []) if _match_cost(him.bbox, p) >= 1.0 or not _same_joints(p, him)]
        seen += any(_match_cost(track[start].bbox, p) < 1.0 for p in others)
    return seen >= 3


SAME_BODY = 0.45  # pieces of one cadet's track: 0.62 or more on all footage; other builds 0.25-0.5


def _another_build(track: dict[int, Pose], subject: dict[int, Pose]) -> bool:
    """Do the limbs say this is another person? Compared only where both face the camera the
    same way; nothing to compare is no evidence against him."""
    from backend.identity import body

    def shapes(tr: dict[int, Pose]) -> dict:
        seen: dict = {}
        for pose in list(tr.values())[:: max(1, len(tr) // 60)]:
            ratios = body.limb_ratios(pose)
            if np.isfinite(ratios).sum() >= 8:
                seen.setdefault(facing(pose), []).append(ratios)
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")  # a joint never seen from this side stays NaN
            return {k: {"ratios": np.nanmedian(np.array(v), axis=0)} for k, v in seen.items() if len(v) >= 5}

    a, b = shapes(track), shapes(subject)
    alike = [s for k in a.keys() & b.keys() if (s := body.similarity(a[k], b[k])) is not None]
    return bool(alike) and float(np.mean(alike)) < SAME_BODY


def main_subject(frames: dict[int, list[Pose]], width: int = 0) -> dict[int, Pose]:
    """Follow every person with IoU tracking and return the dominant one per frame.
    ``width`` of the pictures, if known: people cut off at their edge are ignored."""
    if width:
        frames = {i: [p for p in ps if not cut_off(p, width)] for i, ps in frames.items()}
    tracks: list[dict[int, Pose]] = []
    last: list[np.ndarray] = []
    seen: list[int] = []
    for index in sorted(frames):
        used = set()
        for pose in _dedupe([p for p in frames[index] if p.score >= MIN_PERSON_SCORE]):
            best, best_cost = None, 1.0
            for t, box in enumerate(last):
                if t in used or index - seen[t] > TRACK_LOST_FRAMES:
                    continue
                # Same person if the boxes overlap, or the centres are close relative
                # to body height (arms moving behind the back change the box a lot).
                cost = _match_cost(box, pose)
                if cost < best_cost:
                    best, best_cost = t, cost
            if best is None:
                tracks.append({index: pose})
                last.append(pose.bbox)
                seen.append(index)
                used.add(len(tracks) - 1)
            else:
                tracks[best][index] = pose
                last[best] = pose.bbox
                seen[best] = index
                used.add(best)
    if not tracks:
        return {}
    size = lambda tr: float(np.median([p.bbox[3] - p.bbox[1] for p in tr.values()]))  # noqa: E731
    # dominance = frames seen x median height (the cadet is near and always there)
    subject = dict(max(tracks, key=lambda tr: len(tr) * size(tr)))
    main_size = size(subject)
    # A hand-held camera that is moved makes the subject jump, splitting the track.
    # Pieces that never appear at the same time as the subject and are a similar
    # size are the same person; a bystander appears alongside the subject.
    for tr in sorted(tracks, key=lambda tr: len(tr) * size(tr), reverse=True):  # the cadet before a smaller passer-by
        if tr is subject or size(tr) < 0.6 * main_size:
            continue
        if len(tr.keys() & subject.keys()) <= 3 and not _beside_subject(tr, subject, frames) and not _another_build(tr, subject):
            for index, pose in tr.items():
                subject.setdefault(index, pose)
    return subject


STALL_S = 0.15


def stalled_frames(log: Path, fps: float, frames: int) -> set[int]:
    """Frames of a recording that only repeat a picture because the camera stood still for a
    moment. Scored as if they were real, they would look like a cadet holding his position."""
    try:
        times = [float(line.split(",")[1]) for line in log.read_text(encoding="utf-8").splitlines()[1:]]
    except (OSError, ValueError, IndexError):
        return set()  # not recorded by this app, or no log: every frame counts
    if not times:
        return set()
    edges = [-1 / fps, *times, max(frames / fps, times[-1])]
    return {n for a, b in zip(edges, edges[1:]) if b - a > STALL_S for n in range(int(np.floor(a * fps)) + 1, int(b * fps))}


def load_take(path: str | Path, estimator: PoseEstimator, cache: PoseCache | None = None, progress=None) -> Take:
    path = Path(path)
    videos = {v: path / f"{v}.mp4" for v in VIEW_NAMES if (path / f"{v}.mp4").exists()}
    if not videos:
        raise FileNotFoundError(f"No front/side/back videos in {path}")
    metadata = path / "take.json"
    recorded = json.loads(metadata.read_text(encoding="utf-8")) if metadata.exists() else {}
    if recorded.get("finished") is False:
        raise ValueError("Incomplete take")
    shared = recorded.get("finished") and set(recorded.get("cameras", {})) == set(videos)
    sync = align_views(videos) if not shared and len(videos) > 1 else {v: None for v in videos}
    aligned = {v: (s is None or s.confidence >= 1.2) for v, s in sync.items()}
    offsets = {v: (s.offset if s is not None and aligned[v] else 0.0) for v, s in sync.items()}
    fps, widths, observations = {}, {}, []
    for view, video in videos.items():
        cap = cv2.VideoCapture(str(video))
        fps[view] = cap.get(cv2.CAP_PROP_FPS) or 30.0
        widths[view] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        cap.release()

    def run_view(view: str) -> dict:
        report = (lambda i, n, v=view: progress(v, i, n)) if progress else None
        frames = poses_for_video(videos[view], estimator, cache, progress=report)
        repeats = stalled_frames(path / f"{view}_frames.csv", fps[view], max(frames, default=-1) + 1)
        return main_subject({i: poses for i, poses in frames.items() if i not in repeats}, widths[view])

    # The camera views are independent: decode and estimate them at the same time.
    with ThreadPoolExecutor(max_workers=len(videos), thread_name_prefix="pose-view") as pool:
        subjects = dict(zip(videos, pool.map(run_view, videos)))
    for view, subject in subjects.items():
        for index, pose in subject.items():
            observations.append(Observation(index / fps[view] + offsets[view], view, pose))
    observations.sort(key=lambda o: o.t)
    return Take(path, videos, offsets, fps, observations, aligned)
