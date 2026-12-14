"""Give a returning squad cadet his old ID back.

The tracker keeps identity by floor position, so a cadet who leaves and walks back in somewhere
else (or after a long time) is given a new ID. ``SquadMemory`` remembers what each cadet looks
like (face, and body shape) so such a new ID can be matched to the missing cadet.
"""

from __future__ import annotations

import numpy as np

from backend.identity import body
from backend.identity.face import FaceEngine
from backend.identity.lock import FACE_ACCEPT
from backend.pose.skeleton import Pose

FACE_MARGIN = 0.08  # best face match must beat the next missing cadet by this
BODY_ALONE = 0.75  # body shape only counts when exactly one cadet is missing
SAMPLE_EVERY_S = 1.0
GALLERY = 12


def head_crop(pose: Pose, image: np.ndarray) -> np.ndarray | None:
    from backend.identity.lock import TargetLock

    return TargetLock._head_crop(None, pose, image)


class SquadMemory:
    def __init__(self, faces: FaceEngine | None = None) -> None:
        self.faces = faces if faces is not None and faces.available else None
        self.face: dict[int, list[np.ndarray]] = {}
        self.body: dict[int, list[dict]] = {}
        self._sampled: dict[int, float] = {}

    def describe(self, poses: dict[str, Pose], images: dict[str, np.ndarray]) -> tuple[list[np.ndarray], list[dict]]:
        """Face embeddings and body signatures of one cadet as the cameras see him now."""
        faces, bodies = [], []
        for view, pose in poses.items():
            sig = body.signature(pose)
            if np.isfinite(sig["ratios"]).sum() >= 8:
                bodies.append(sig)
            if self.faces is not None and view in images:
                crop = head_crop(pose, images[view])
                found = self.faces.best_face(crop) if crop is not None else None
                if found is not None:
                    faces.append(found[0])
        return faces, bodies

    def learn(self, track_id: int, poses: dict[str, Pose], images: dict[str, np.ndarray], t: float) -> None:
        if t - self._sampled.get(track_id, -1e9) < SAMPLE_EVERY_S:
            return
        self._sampled[track_id] = t
        faces, bodies = self.describe(poses, images)
        self.face[track_id] = (self.face.get(track_id, []) + faces)[-GALLERY:]
        self.body[track_id] = (self.body.get(track_id, []) + bodies)[-GALLERY:]

    def recognise(self, faces: list[np.ndarray], bodies: list[dict], missing: list[int]) -> int | None:
        """Which of the ``missing`` cadets is this? None unless clearly one of them."""
        scores = []
        for track_id in missing:
            gallery = self.face.get(track_id)
            if faces and gallery:
                scores.append((max(float(np.dot(f, g)) for f in faces for g in gallery), track_id))
        if scores:
            scores.sort(reverse=True)
            best, track_id = scores[0]
            if best >= FACE_ACCEPT and (len(scores) == 1 or best - scores[1][0] >= FACE_MARGIN):
                return track_id
            return None  # a face was seen and it is not one of them clearly enough
        if len(missing) == 1:
            sims = [s for a in bodies for b in self.body.get(missing[0], []) if (s := body.similarity(a, b, widths=False)) is not None]
            if sims and float(np.median(sims)) >= BODY_ALONE:
                return missing[0]
        return None
