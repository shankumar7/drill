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

# set from measured pairs on the drill footage (different people p99 0.49, same person median 0.7+)
FACE_ACCEPT = 0.50  # cosine similarity of ArcFace embeddings: same person above this
FACE_KEEP = 0.30  # looser while already following the person by position
FACE_ADD = 0.60  # confident enough to learn from
LEARN_AFTER_FACE_S = 5.0  # this long after a face match, a lone person teaches that camera's body gallery
BODY_ACCEPT = 0.62
BODY_KEEP = 0.35
# one person in this camera while another camera recognises him by face right now: they all watch the
# same drill square, so a looser body match is enough (a clearly different build is still refused)
BODY_ACCEPT_BACKED = 0.45
BACKED_S = 2.0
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
    face_t: float = -1e9  # last time the face confirmed him here
    learned_t: float = -1e9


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
        found = self.faces.best_face(image_bgr, min_px=40)
        if found is None:
            return False
        with self._mutex:
            self.face_gallery = [found[0]]
            self.enrolled = True
        return True

    def status(self) -> str:
        if not self.enrolled:
            return "waiting for the cadet"
        modes = [v.mode for v in list(self.views.values())]
        return "target locked" if any(m != "searching" for m in modes) else "searching for the cadet"

    def camera_mode(self, view: str) -> str:
        """For the camera tile: how this camera has the cadet (face / body / position), or searching."""
        st = self.views.get(view)
        return "searching" if st is None or st.mode == "searching" else f"locked ({st.mode})"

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

    def _body_sim(self, sig: dict, view: str) -> float | None:
        # this camera's own samples if it has any; otherwise others, ignoring view-dependent widths
        own = [g for g in self.body_gallery if g.get("view") == view]
        pool, widths = (own, True) if len(own) >= 3 else (self.body_gallery, False)
        sims = [s for g in pool if (s := body.similarity(sig, g, widths)) is not None]
        if not sims:
            return None
        return float(np.mean(sorted(sims)[-3:]))

    def _backed(self, view: str, t: float) -> bool:
        """Is he being recognised by face in some other camera at this moment?"""
        return any(name != view and abs(t - v.face_t) < BACKED_S for name, v in list(self.views.items()))

    def _learn(self, view: str, face_emb: np.ndarray | None, sig: dict) -> None:
        with self._mutex:
            if face_emb is not None and (not self.face_gallery or max(float(np.dot(face_emb, g)) for g in self.face_gallery) < 0.92):
                self.face_gallery = (self.face_gallery + [face_emb])[-GALLERY_MAX:]
            if np.isfinite(sig["ratios"]).sum() >= 8:
                mine = [g for g in self.body_gallery if g.get("view") == view][-GALLERY_MAX:]
                others = [g for g in self.body_gallery if g.get("view") != view]
                self.body_gallery = others + mine + [{**sig, "view": view}]

    # ------------------------------------------------------------------ main entry

    def select(self, view: str, image: np.ndarray, poses: list[Pose], t: float) -> Pose | None:
        """The target among ``poses`` seen by camera ``view`` at time ``t``, or None."""
        st = self._state(view)
        cands = _dedupe(poses)
        if st.last_bbox is not None and t - st.last_t >= REACQUIRE_GAP_S:
            st.last_bbox, st.mode = None, "searching"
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
                verdict = self._verify(view, image, tracked, st, t)
                if verdict is False:
                    tracked, st.last_bbox, st.mode = None, None, "searching"
            if tracked is not None:
                st.last_bbox, st.last_t = tracked.bbox.copy(), t
                sure = t - st.face_t < LEARN_AFTER_FACE_S or self._backed(view, t)
                if len(cands) == 1 and sure and t - st.learned_t > 0.5:
                    st.learned_t = t  # e.g. he turns his back: keep learning his shape from this camera
                    self._learn(view, None, body.signature(tracked))
                return tracked
        if t < st.next_search:
            return None
        st.next_search = t + SEARCH_EVERY_S
        return self._reacquire(view, image, cands, st, t)

    def _verify(self, view: str, image: np.ndarray, pose: Pose, st: _View, t: float) -> bool | None:
        sim, emb = self._face_sim(pose, image)
        sig = body.signature(pose)
        if sim is not None:
            if sim < FACE_KEEP:
                return False
            st.verified_t, st.mode = t, "face"
            if sim >= FACE_ACCEPT:
                st.face_t = t
            if sim >= FACE_ADD:
                self._learn(view, emb, sig)
            return True
        bsim = self._body_sim(sig, view)
        if bsim is not None and bsim < BODY_KEEP:
            return False
        st.verified_t = t - VERIFY_S * 0.5  # no face: check again soon, but do not stall
        return None

    def _reacquire(self, view: str, image: np.ndarray, cands: list[Pose], st: _View, t: float) -> Pose | None:
        scored = []
        for c in cands:
            sim, emb = self._face_sim(c, image)
            sig = body.signature(c)
            bsim = self._body_sim(sig, view)
            if sim is not None:
                if sim >= FACE_ACCEPT:
                    scored.append((1.0 + sim, c, "face", emb, sig))
            elif bsim is not None and bsim >= (BODY_ACCEPT_BACKED if len(cands) == 1 and self._backed(view, t) else BODY_ACCEPT):
                scored.append((bsim, c, "body", None, sig))
        if not scored:
            return None
        scored.sort(key=lambda s: -s[0])
        score, pose, kind, emb, sig = scored[0]
        if kind == "body" and len(cands) > 1:
            others = [self._body_sim(body.signature(c), view) for c in cands if c is not pose]
            others = [o for o in others if o is not None]
            if others and score - max(others) < BODY_MARGIN:
                return None  # cannot tell him from the others by body alone
        st.last_bbox, st.last_t, st.verified_t, st.mode = pose.bbox.copy(), t, t, kind
        if kind == "face":
            st.face_t = t
            if score - 1.0 >= FACE_ADD:
                self._learn(view, emb, sig)
        return pose

    def _auto_enrol(self, view: str, image: np.ndarray, cands: list[Pose], tracked: Pose | None, st: _View, t: float) -> Pose | None:
        """No photo: the first camera to see someone follows the nearest person for ~1 s and learns him;
        cameras that see one person at that moment learn his shape from their own angle."""
        with self._mutex:
            if self._enrol_view is None:
                self._enrol_view = view
            mine = self._enrol_view == view
        if not mine:
            # The cadet is asked to stand alone while being learned, so a camera that sees exactly one
            # person now is seeing him from another angle: learn that view's body shape too.
            if len(cands) != 1:
                return None
            sig = body.signature(cands[0])
            if t - st.learned_t >= 0.1:
                st.learned_t = t
                self._learn(view, None, sig)
            st.last_bbox, st.last_t, st.verified_t, st.mode = cands[0].bbox.copy(), t, t, "position"
            return cands[0]
        pose = tracked
        if pose is None:
            pose = max(cands, key=lambda p: p.bbox[3] - p.bbox[1])
            with self._mutex:
                self._enrol_samples = 0
                self.body_gallery, self.face_gallery = [], []
        sig = body.signature(pose)
        emb = None
        if self.faces is not None:
            crop = self._head_crop(pose, image)
            found = self.faces.best_face(crop) if crop is not None else None
            emb = found[0] if found else None
        if np.isfinite(sig["ratios"]).sum() >= 8:
            with self._mutex:
                self.body_gallery.append({**sig, "view": view})
                if emb is not None:
                    self.face_gallery.append(emb)
                self._enrol_samples += 1
                done = self._enrol_samples >= ENROL_SAMPLES
                if done:
                    self.enrolled = True
        st.last_bbox, st.last_t, st.verified_t, st.mode = pose.bbox.copy(), t, t, "position"
        return pose
