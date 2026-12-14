"""Lock onto the one cadet being evaluated and re-find him in every camera.

* The target is learned once (from the cadet's photo, or by watching the person who steps
  in front of the cameras for ~1 s) as a face embedding plus body-structure signatures.
* Each camera then follows that person by position from frame to frame, re-checks the
  identity every fraction of a second, and, after he leaves and re-enters the view, finds
  him again by face / body instead of taking whoever is nearest. Nobody else is ever
  returned: a camera that cannot see the target reports nothing.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import cv2
import numpy as np

from backend.drill.take import _dedupe, _match_cost
from backend.identity import body
from backend.identity.face import FaceEngine
from backend.pose.skeleton import Pose

FACE_ACCEPT = 0.40  # cosine similarity of ArcFace embeddings: same person above this (kept strict: far cameras give small faces)
FACE_KEEP = 0.28  # looser while already following the person by position
FACE_ADD = 0.55  # confident enough to learn from
BODY_ACCEPT = 0.62
BODY_KEEP = 0.35
BODY_MARGIN = 0.10  # best body match must beat the runner-up by this when several people are in view
REACQUIRE_GAP_S = 1.0  # out of view longer than this: identify again instead of following by position
VERIFY_S = 0.6
SEARCH_EVERY_S = 0.15
ENROL_SAMPLES = 10
GALLERY_MAX = 30


@dataclass
class _View:
    last_bbox: np.ndarray | None = None
    last_t: float = -1e9
    verified_t: float = -1e9
    next_search: float = -1e9
    mode: str = "searching"  # searching | face | body | position


class TargetLock:
    def __init__(self, faces: FaceEngine | None = None) -> None:
        self.faces = faces if faces is not None and faces.available else None
        self._mutex = threading.Lock()
        self.face_gallery: list[np.ndarray] = []
        self.body_gallery: list[dict] = []
        self.enrolled = False
        self._enrol_view: str | None = None
        self._enrol_samples = 0
        self.views: dict[str, _View] = {}

    # ------------------------------------------------------------------ enrolment

    def reset(self) -> None:
        """Forget the target: the next person to step in front of the cameras is learned."""
        with self._mutex:
            self.face_gallery, self.body_gallery = [], []
            self.enrolled = False
            self._enrol_view, self._enrol_samples = None, 0
            self.views = {}

    def enrol_from_photo(self, image_bgr: np.ndarray) -> bool:
        """Learn the target's face from a portrait (e.g. the cadet's registration photo)."""
        if self.faces is None:
            return False
        found = self.faces.best_face(image_bgr, min_size=40)
        if found is None:
            return False
        with self._mutex:
            self.face_gallery = [found[0]]
            self.enrolled = True
        return True

    def status(self) -> str:
        if not self.enrolled:
            return "waiting for the cadet"
        modes = [v.mode for v in self.views.values()]
        return "target locked" if any(m != "searching" for m in modes) else "searching for the cadet"

    # ------------------------------------------------------------------ helpers

    def _state(self, view: str) -> _View:
        with self._mutex:
            return self.views.setdefault(view, _View())

    def _head_crop(self, pose: Pose, image: np.ndarray) -> np.ndarray | None:
        h, w = image.shape[:2]
        if pose.has("head", "neck", min_conf=0.3):
            top, neck = pose.xy("head"), pose.xy("neck")
            centre = (top + neck) / 2
            side = 2.4 * float(np.linalg.norm(top - neck))
        else:
            x0, y0, x1, y1 = pose.bbox
            side = 0.30 * (y1 - y0)
            centre = np.array([(x0 + x1) / 2, y0 + side * 0.5])
        if side < 24:
            return None
        x0, x1 = int(max(0, centre[0] - side / 2)), int(min(w, centre[0] + side / 2))
        y0, y1 = int(max(0, centre[1] - side / 2)), int(min(h, centre[1] + side / 2))
        if x1 - x0 < 24 or y1 - y0 < 24:
            return None
        return image[y0:y1, x0:x1]

    def _face_sim(self, pose: Pose, image: np.ndarray) -> tuple[float | None, np.ndarray | None]:
        if self.faces is None or not self.face_gallery:
            return None, None
        crop = self._head_crop(pose, image)
        if crop is None:
            return None, None
        found = self.faces.best_face(crop)
        if found is None:
            return None, None
        emb = found[0]
        return float(max(float(np.dot(emb, g)) for g in self.face_gallery)), emb

    def _body_sim(self, sig: dict) -> float | None:
        sims = [s for g in self.body_gallery if (s := body.similarity(sig, g)) is not None]
        if not sims:
            return None
        return float(np.mean(sorted(sims)[-3:]))

    def _learn(self, face_emb: np.ndarray | None, sig: dict) -> None:
        with self._mutex:
            if face_emb is not None and (not self.face_gallery or max(float(np.dot(face_emb, g)) for g in self.face_gallery) < 0.92):
                self.face_gallery = (self.face_gallery + [face_emb])[-GALLERY_MAX:]
            if np.isfinite(sig["ratios"]).sum() >= 8:
                self.body_gallery = (self.body_gallery + [sig])[-GALLERY_MAX * 2 :]

    # ------------------------------------------------------------------ main entry

    def select(self, view: str, image: np.ndarray, poses: list[Pose], t: float) -> Pose | None:
        """The target among ``poses`` seen by camera ``view`` at time ``t``, or None."""
        st = self._state(view)
        cands = _dedupe(poses)
        if not cands:
            return None
        tracked = None
        if st.last_bbox is not None and t - st.last_t < REACQUIRE_GAP_S:
            best = min(cands, key=lambda p: _match_cost(st.last_bbox, p))
            if _match_cost(st.last_bbox, best) < 1.0:
                tracked = best
        if not self.enrolled:
            return self._auto_enrol(view, image, cands, tracked, st, t)
        if tracked is not None:
            if t - st.verified_t >= VERIFY_S:
                verdict = self._verify(image, tracked, st, t)
                if verdict is False:
                    tracked, st.last_bbox, st.mode = None, None, "searching"
            if tracked is not None:
                st.last_bbox, st.last_t = tracked.bbox.copy(), t
                return tracked
        if t < st.next_search:
            return None
        st.next_search = t + SEARCH_EVERY_S
        return self._reacquire(image, cands, st, t)

    def _verify(self, image: np.ndarray, pose: Pose, st: _View, t: float) -> bool | None:
        sim, emb = self._face_sim(pose, image)
        sig = body.signature(pose, image)
        if sim is not None:
            if sim < FACE_KEEP:
                return False
            st.verified_t, st.mode = t, "face"
            if sim >= FACE_ADD:
                self._learn(emb, sig)
            return True
        bsim = self._body_sim(sig)
        if bsim is not None and bsim < BODY_KEEP:
            return False
        st.verified_t = t - VERIFY_S * 0.5  # no face: check again soon, but do not stall
        return None

    def _reacquire(self, image: np.ndarray, cands: list[Pose], st: _View, t: float) -> Pose | None:
        scored = []
        for c in cands:
            sim, emb = self._face_sim(c, image)
            sig = body.signature(c, image)
            bsim = self._body_sim(sig)
            if sim is not None:
                if sim >= FACE_ACCEPT:
                    scored.append((1.0 + sim, c, "face", emb, sig))
            elif bsim is not None and bsim >= BODY_ACCEPT:
                scored.append((bsim, c, "body", None, sig))
        if not scored:
            return None
        scored.sort(key=lambda s: -s[0])
        score, pose, kind, emb, sig = scored[0]
        if kind == "body" and len(cands) > 1:
            others = [self._body_sim(body.signature(c, image)) for c in cands if c is not pose]
            others = [o for o in others if o is not None]
            if others and score - max(others) < BODY_MARGIN:
                return None  # cannot tell him from the others by body alone
        st.last_bbox, st.last_t, st.verified_t, st.mode = pose.bbox.copy(), t, t, kind
        if kind == "face" and score - 1.0 >= FACE_ADD:
            self._learn(emb, sig)
        return pose

    def _auto_enrol(self, view: str, image: np.ndarray, cands: list[Pose], tracked: Pose | None, st: _View, t: float) -> Pose | None:
        """No photo: the first camera to see someone follows the nearest person for ~1 s and learns him."""
        with self._mutex:
            if self._enrol_view is None:
                self._enrol_view = view
            mine = self._enrol_view == view
        if not mine:
            return None
        pose = tracked
        if pose is None:
            pose = max(cands, key=lambda p: p.bbox[3] - p.bbox[1])
            with self._mutex:
                self._enrol_samples = 0
                self.body_gallery, self.face_gallery = [], []
        sig = body.signature(pose, image)
        emb = None
        if self.faces is not None:
            crop = self._head_crop(pose, image)
            found = self.faces.best_face(crop) if crop is not None else None
            emb = found[0] if found else None
        if np.isfinite(sig["ratios"]).sum() >= 8:
            with self._mutex:
                self.body_gallery.append(sig)
                if emb is not None:
                    self.face_gallery.append(emb)
                self._enrol_samples += 1
                done = self._enrol_samples >= ENROL_SAMPLES
                if done:
                    self.enrolled = True
        st.last_bbox, st.last_t, st.verified_t, st.mode = pose.bbox.copy(), t, t, "position"
        return pose
