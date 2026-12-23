"""Lock onto the one cadet being evaluated and re-find him in every camera.

* The target is learned once (from the cadet's photo, or by watching the person who steps
  in front of the cameras for ~1 s) as a face embedding plus body-structure signatures.
* With floor calibration, a camera also knows *where* he is standing: once any camera is
  sure of him, the others take the person on that spot, whatever angle they see him from.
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

from backend.drill.take import _dedupe, _iou, _match_cost, cut_off
from backend.drill.features import Facing, facing
from backend.identity import body
from backend.identity.face import FaceEngine
from backend.identity.gesture import HandSignal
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
BODY_DOUBTS = 3  # a raised knee or a stamp distorts the body for a moment; only a lasting mismatch counts
SEARCH_EVERY_S = 0.15
ENROL_SAMPLES = 10
FLOOR_MATCH_CM = 70.0  # a person this close to where he stands is him (calibration + foot-point error)
FLOOR_REJECT_CM = 150.0  # this far from that spot is certainly someone else
FLOOR_CLEAR_CM = 40.0  # the next nearest person must be this much further away, or it is ambiguous
FIX_FRESH_S = 0.5  # floor positions older than this are not used
FLOOR_TRUST_S = 15.0  # a camera keeps reporting his position this long after it last saw his face
GALLERY_MAX = 30


@dataclass
class _View:
    last_bbox: np.ndarray | None = None
    last_t: float = -1e9
    verified_t: float = -1e9
    next_search: float = -1e9
    doubts: int = 0  # body checks failed in a row while following him by position
    mode: str = "searching"  # searching | face | body | position
    face_t: float = -1e9  # last time the face confirmed him here
    learned_t: float = -1e9
    anchor_t: float = -1e9  # identity last established here by face or enrolment
    fix: tuple[float, np.ndarray] | None = None  # (time, floor x,y cm) as this camera sees him
    shape: tuple | None = None  # size of this camera's pictures
    last_sig: dict | None = None  # body in the previous picture: a sudden change means another person
    trusted: bool = False  # followed without a break or a mix-up since his face was last recognised
    doubt_t: float | None = None  # since when this may be somebody else
    jumped: bool = False  # his body changed from one picture to the next, and no check has cleared it yet
    floor_face_t: float = -1e9  # last look at the face of the person standing on his spot
    floor_ok_t: float = -1e9  # since when the floor position alone has been believed
    floor_bad_t: float = -1e9  # the person on his spot turned out to be somebody else


class TargetLock:
    def __init__(self, faces: FaceEngine | None = None, floors: dict | None = None, signal_view: str | None = None) -> None:
        # camera that watches for the hand signal; None: the person who steps in front is learned
        self.signal_view = signal_view
        self.signal = HandSignal() if signal_view else None
        self._signalled = False
        self._refused = False  # the last signal came from someone who is not the selected cadet
        self._photo: np.ndarray | None = None  # the selected cadet's face, kept across re-locks
        self.faces = faces if faces is not None and faces.available else None
        self._mutex = threading.RLock()
        self.face_gallery: list[np.ndarray] = []
        self.body_gallery: list[dict] = []
        self.enrolled = False
        self._enrol_view: str | None = None
        self._enrol_samples = 0
        self.views: dict[str, _View] = {}
        self._wrong: dict[str, float] = {}  # camera -> from when on it followed somebody else
        # camera -> calibrated GroundPlaneMapper; positions only help when two or more share a floor
        self.floors = {k: m for k, m in (floors or {}).items() if m.is_ready}
        if len(self.floors) < 2:
            self.floors = {}

    # ------------------------------------------------------------------ floor position

    def _floor_xy(self, view: str, pose: Pose) -> np.ndarray | None:
        """Where this person stands, in floor cm; None without calibration or visible feet."""
        mapper = self.floors.get(view)
        shape = self.views[view].shape if view in self.views else None
        if mapper is None or not pose.has("left_ankle", "right_ankle", min_conf=0.3):
            return None
        if shape is not None and not mapper.matches_geometry(shape):
            return None
        return mapper.transform_points(np.array([pose.foot_point]))[0]

    def _expected_xy(self, view: str, t: float) -> np.ndarray | None:
        """Where the other cameras see him standing right now."""
        fixes = [v.fix[1] for n, v in list(self.views.items()) if n != view and v.fix and abs(t - v.fix[0]) < FIX_FRESH_S]
        return np.median(fixes, axis=0) if fixes else None

    def _report_position(self, view: str, st: _View, pose: Pose, t: float) -> None:
        # only cameras that identified him themselves report, so a position match cannot confirm itself
        if t - st.anchor_t < FLOOR_TRUST_S:
            xy = self._floor_xy(view, pose)
            if xy is not None:
                st.fix = (t, xy)

    def _by_floor(self, view: str, cands: list[Pose], expected: np.ndarray) -> tuple[Pose | None, bool]:
        """(the person standing on his spot, True if the floor position settles the question)."""
        dist = [(float(np.linalg.norm(xy - expected)), c) for c in cands if (xy := self._floor_xy(view, c)) is not None]
        if not dist:
            return None, False
        dist.sort(key=lambda d: d[0])
        best, pose = dist[0]
        if best <= FLOOR_MATCH_CM and (len(dist) == 1 or dist[1][0] - best >= FLOOR_CLEAR_CM):
            return pose, True
        # everyone with visible feet is far from the spot: he is not in this picture
        return None, len(dist) == len(cands) and best > FLOOR_REJECT_CM

    # ------------------------------------------------------------------ enrolment

    def reset(self) -> None:
        """Forget the target: the next person to step in front of the cameras is learned."""
        with self._mutex:
            self.face_gallery, self.body_gallery = [], []
            self.enrolled = False
            self._enrol_view, self._enrol_samples = None, 0
            self.views, self._wrong = {}, {}
            self._signalled = self._refused = False
            if self.signal is not None:
                self.signal = HandSignal()
                self.face_gallery = [] if self._photo is None else [self._photo]

    def enrol_from_photo(self, image_bgr: np.ndarray) -> bool:
        """Learn the target's face from a portrait (e.g. the cadet's registration photo)."""
        if self.faces is None:
            return False
        found = self.faces.best_face(image_bgr, min_px=40)
        if found is None:
            return False
        with self._mutex:
            self._photo = found[0]
            self.face_gallery = [found[0]]
            self.enrolled = self.signal is None  # with the hand signal, he still has to give it
        return True

    def status(self) -> str:
        with self._mutex:
            return self._status()

    def _status(self) -> str:
        if not self.enrolled:
            if self.signal is not None and not self._signalled:
                if self.signal.started:
                    return "good - now raise the OTHER hand"
                if self._refused:
                    return "that signal was not from the selected cadet - cadet, raise one hand, then the other"
                return "cadet: raise one hand above your head, then the other"
            return "waiting for the cadet"
        modes = [v.mode for v in list(self.views.values())]
        return "target locked" if any(m != "searching" for m in modes) else "searching for the cadet"

    def in_doubt(self, t: float) -> bool:
        """Some camera may be following somebody else right now: nothing should be judged until it is settled."""
        with self._mutex:
            # one odd check alone is usually a raised knee or a stamp, so two signs are needed
            return any(v.doubts + v.jumped >= 2 and v.last_bbox is not None and t - v.last_t < REACQUIRE_GAP_S for v in self.views.values())

    def take_wrong(self) -> dict[str, float]:
        """Cameras found to have followed somebody else, and since when: what they saw from then on is not his."""
        with self._mutex:
            wrong, self._wrong = self._wrong, {}
            return wrong

    def _drop(self, view: str, st: _View, since: float | None) -> None:
        if since is not None:
            self._wrong[view] = min(since, self._wrong.get(view, since))
        st.last_bbox, st.mode, st.doubts, st.doubt_t = None, "searching", 0, None
        st.last_sig, st.trusted, st.jumped = None, False, False
        st.anchor_t, st.fix = -1e9, None

    def _watch(self, st: _View, pose: Pose, alone: bool, t: float) -> dict:
        """His body signature; stops trusting the last face match when somebody may have taken his place."""
        sig = body.signature(pose)
        if not alone or t - st.last_t > 0.3:
            st.trusted = False
        if st.last_sig is not None and t - st.last_t <= 0.3:
            same = body.similarity(sig, st.last_sig)
            if same is not None and same < BODY_KEEP:  # a turning man changes little from one picture to the next
                st.trusted = False
                st.doubt_t = t if st.doubt_t is None else st.doubt_t
                if not st.jumped:
                    st.jumped, st.verified_t = True, -1e9  # check him now, not in half a second
        if np.isfinite(sig["ratios"]).sum() >= 8:
            st.last_sig = sig
        return sig

    def camera_mode(self, view: str) -> str:
        """For the camera tile: how this camera has the cadet (face / body / position), or searching."""
        with self._mutex:
            return self._camera_mode(view)

    def _camera_mode(self, view: str) -> str:
        if not self.enrolled and self.signal is not None and not self._signalled and view == self.signal_view:
            return "raise the OTHER hand" if self.signal.started else "raise one hand"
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
        sim = float(max(float(np.dot(emb, g)) for g in self.face_gallery))
        if sim < FACE_ACCEPT and facing(pose) != Facing.FRONT:
            return None, None  # half a face, side on, hardly matches even the same man: no evidence either way
        return sim, emb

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
        with self._mutex:
            st = self._state(view)
            st.shape = image.shape
            cands = [p for p in _dedupe(poses) if not cut_off(p, image.shape[1])]
            if st.last_bbox is not None and t - st.last_t >= REACQUIRE_GAP_S:
                self._drop(view, st, st.doubt_t)
            if not cands:
                return None
            tracked = None
            if st.last_bbox is not None and t - st.last_t < REACQUIRE_GAP_S:
                best = min(cands, key=lambda p: _match_cost(st.last_bbox, p))
                if _match_cost(st.last_bbox, best) < 1.0:
                    tracked = best
            if not self.enrolled and self.signal is not None and not self._signalled:
                if view != self.signal_view or (signaller := self.signal.update(cands, t)) is None:
                    return None  # nobody is followed or scored until someone gives the signal
                sim = self._face_sim(signaller, image)[0] if self._photo is not None else None
                self._refused = sim is not None and sim < FACE_KEEP  # no visible face: accept the signal
                if self._refused:
                    return None
                self._signalled, self._enrol_view = True, view
                st.last_bbox, st.last_t = signaller.bbox.copy(), t
                tracked = signaller
            if not self.enrolled:
                chosen = self._auto_enrol(view, image, cands, tracked, st, t)
                if chosen is not None:
                    self._report_position(view, st, chosen, t)
                return chosen
            expected = self._expected_xy(view, t)
            if expected is not None and t - st.face_t >= VERIFY_S and t - st.floor_bad_t >= VERIFY_S:
                pose, settled = self._by_floor(view, cands, expected)
                if pose is not None and (pose is not tracked or t - st.floor_face_t >= VERIFY_S):
                    st.floor_face_t = t
                    sim, _ = self._face_sim(pose, image)
                    if sim is not None and sim < FACE_KEEP:  # somebody else stands there: the calibration may be off
                        st.floor_bad_t = t
                        self._drop(view, st, st.floor_ok_t if tracked is pose and st.mode == "floor" else None)
                        return None
                    if sim is not None and sim >= FACE_ACCEPT:
                        st.face_t = st.anchor_t = t
                if pose is not None:
                    if st.mode != "floor" or pose is not tracked:
                        st.floor_ok_t = t
                        st.last_sig = None
                    sig = self._watch(st, pose, len(cands) == 1, t)
                    st.last_bbox, st.last_t, st.verified_t, st.mode = pose.bbox.copy(), t, t, "floor"
                    if len(cands) == 1 and st.doubt_t is None and t - st.learned_t > 0.5:
                        st.learned_t = t
                        self._learn(view, None, sig)
                    st.doubt_t, st.doubts, st.jumped = None, 0, False  # where he stands settles it
                    return pose
                if settled:
                    st.last_bbox, st.mode = None, "searching"
                    return None
            if tracked is not None:
                alone = all(c is tracked or _iou(c.bbox, tracked.bbox) == 0 for c in cands)
                sig = self._watch(st, tracked, alone, t)
                if t - st.verified_t >= VERIFY_S:
                    verdict = self._verify(view, image, tracked, st, t)
                    if verdict is False:
                        self._drop(view, st, t if st.doubt_t is None else st.doubt_t)
                        tracked = None
                if tracked is not None:
                    st.last_bbox, st.last_t = tracked.bbox.copy(), t
                    # his face vouches for later pictures only while nobody can have taken his place
                    sure = (st.trusted and t - st.face_t < LEARN_AFTER_FACE_S) or self._backed(view, t)
                    if alone and sure and st.doubt_t is None and t - st.learned_t > 0.5:
                        st.learned_t = t
                        self._learn(view, None, sig)
                    if st.mode == "floor":
                        st.mode = "position"
                    if st.doubt_t is None:
                        self._report_position(view, st, tracked, t)
                    else:
                        st.fix = None
                    return tracked
            if t < st.next_search:
                return None
            st.next_search = t + SEARCH_EVERY_S
            pose = self._reacquire(view, image, cands, st, t)
            if pose is not None:
                self._report_position(view, st, pose, t)
            return pose

    def _verify(self, view: str, image: np.ndarray, pose: Pose, st: _View, t: float) -> bool | None:
        sim, emb = self._face_sim(pose, image)
        sig = body.signature(pose)
        if sim is not None:
            if sim < FACE_KEEP:
                return False
            st.verified_t, st.mode, st.doubts, st.doubt_t, st.jumped = t, "face", 0, None, False
            if sim >= FACE_ACCEPT:
                st.face_t = st.anchor_t = t
                st.trusted = True
            if sim >= FACE_ADD:
                self._learn(view, emb, sig)
            return True
        bsim = self._body_sim(sig, view)
        if bsim is not None and bsim < BODY_KEEP:
            st.doubts += 1
            st.doubt_t = t if st.doubt_t is None else st.doubt_t
        else:
            st.doubts, st.doubt_t, st.jumped = 0, None, False
        if st.doubts >= BODY_DOUBTS:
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
        if kind != "face":
            st.anchor_t = -1e9  # found by body only: not sure enough to tell other cameras where he is
        st.last_sig, st.doubts, st.doubt_t, st.jumped = sig, 0, None, False
        if kind == "face":
            st.trusted = True
            st.face_t = st.anchor_t = t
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
            chosen = cands[0] if len(cands) == 1 else None
            expected = self._expected_xy(view, t)
            if expected is not None:
                by_floor, settled = self._by_floor(view, cands, expected)
                if by_floor is not None or settled:
                    chosen = by_floor
            if chosen is None:
                return None
            sig = body.signature(chosen)
            if t - st.learned_t >= 0.1:
                st.learned_t = t
                self._learn(view, None, sig)
            st.last_bbox, st.last_t, st.verified_t, st.mode = chosen.bbox.copy(), t, t, "position"
            return chosen
        pose = tracked
        if pose is None and self.signal is not None:
            # lost while being learned: never swap to whoever is nearest, ask for the signal again
            with self._mutex:
                self._signalled, self._enrol_view, self._enrol_samples = False, None, 0
                self.body_gallery = []
                self.face_gallery = [] if self._photo is None else [self._photo]
            st.last_bbox, st.mode = None, "searching"
            return None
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
        st.anchor_t = t  # the person being learned is the target by definition
        return pose
