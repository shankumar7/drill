"""Multi-camera, group-level persistent tracking of cadets on a shared floor plane.

Why this design
---------------
Single-camera trackers (SORT, DeepSORT, ByteTrack, BoT-SORT, OC-SORT) give each
camera its *own* IDs, and they swap IDs when one cadet passes behind another.
Appearance re-identification (the "Deep" in DeepSORT) is weak here because every
cadet wears the same uniform.

What *is* reliable on a drill square is geometry: every camera sees the same
floor. Each camera is calibrated once with a floor homography (image pixels ->
floor centimetres). A detection's foot point is projected onto the floor, and
all cameras vote for the same physical position. Identity therefore lives in
floor coordinates, not in any one camera, so:

* a cadet hidden from one camera is still tracked by the others;
* a cadet hidden from *all* cameras for a while is re-acquired with the same ID
  when they reappear near where they were lost (cadets do not swap places in a
  formation);
* each global track carries, per camera, the index of the detection that belongs
  to it, so the rule engine can evaluate each cadet from every view.

Measurement error is not a circle: a camera measures left-right position on the
floor precisely but depth (along its line of sight) poorly, and more poorly the
further and lower it is. Each projected point therefore carries a full 2x2
covariance derived from the homography's Jacobian. Cameras are fused in
information form, so the front camera's precise left-right reading corrects a
flank camera's poor depth reading and vice versa. Tracks are constant-velocity
Kalman filters; association uses Mahalanobis distance and optimal assignment.

Time always comes from the caller's frame timestamps, never the wall clock, so
recorded footage replays deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import lap
import numpy as np

from backend.calibration.ground_plane import GroundPlaneMapper


@dataclass(slots=True)
class CameraDetection:
    """One person detected by one camera in one frame."""

    camera_id: int
    foot_px: np.ndarray  # (x, y) image point between the feet / bottom-centre of bbox
    confidence: float = 1.0
    index: int = -1  # caller's index of this detection in the camera's detection list


class TrackState(str, Enum):
    TENTATIVE = "tentative"
    CONFIRMED = "confirmed"
    LOST = "lost"


@dataclass
class GlobalTrack:
    track_id: int  # 0 while tentative; a stable public ID once confirmed
    position: np.ndarray  # floor (x, y) in cm
    velocity: np.ndarray  # cm / s
    cov: np.ndarray  # 4x4 Kalman covariance of (x, y, vx, vy)
    last_update: float
    state: TrackState = TrackState.TENTATIVE
    hits: int = 1
    misses: int = 0
    lost_since: float | None = None
    cadet_name: str | None = None
    slot: str | None = None
    views: dict[int, int] = field(default_factory=dict)  # camera_id -> detection index this frame
    # Set when the track is lost: its estimated position then, and where the other
    # confirmed cadets were at that moment (track_id -> position).
    lost_position: np.ndarray | None = None
    squad_at_loss: dict[int, np.ndarray] | None = None

    def predict(self, t: float, max_horizon: float | None = None) -> np.ndarray:
        dt = max(0.0, t - self.last_update)
        if max_horizon is not None:
            dt = min(dt, max_horizon)
        return self.position + self.velocity * dt


@dataclass(slots=True)
class TrackerConfig:
    detector_sigma_px: float = 6.0  # typical error of the foot point from the pose model
    floor_sigma_cm: float = 5.0  # error floor: calibration error, body sway, foot-point ambiguity
    gate_sigmas: float = 3.0  # Mahalanobis gate (3 sigma ~ 99% for 2-D)
    max_gate_cm: float = 100.0  # hard cap: nobody moves a metre between two frames
    tentative_gate_cm: float = 50.0  # tighter cap until a track has proven it is a real cadet
    lost_gate_cm: float = 60.0  # re-acquisition radius for a lost track (in addition to the gate)
    new_track_cluster_cm: float = 40.0  # cross-camera clustering radius for births (always joined)
    # Views further apart are still one person when their errors explain the gap (far
    # cameras are poor at depth), up to this distance.
    max_cluster_cm: float = 90.0
    # In a formation many cadets are visible to only one camera (ranks hide each
    # other), so a single camera may start a track; clutter is rejected because it
    # must then be re-detected in the same floor spot for confirm_hits frames.
    min_cameras_for_birth: int = 1
    confirm_hits: int = 5
    birth_exclusion_cm: float = 45.0  # never start a new track this close to an existing one
    # Detections whose floor position is this uncertain (far away, near the horizon,
    # spectators) carry no useful information and would look compatible with every
    # track, so they are discarded.
    max_measurement_sigma_cm: float = 60.0
    # Optional drill area (x_min, y_min, x_max, y_max) in floor cm; detections whose
    # feet fall outside it (spectators, instructors off the square) are ignored.
    floor_roi: tuple[float, float, float, float] | None = None
    max_misses_before_lost: int = 5
    max_lost_seconds: float = 30.0  # after this a lost track is deleted
    coast_seconds: float = 1.5  # how long a track keeps moving on its last velocity unseen
    accel_sigma_cm_s2: float = 150.0  # Kalman process noise: how hard cadets change speed
    # Online adaptation of detector_sigma_px to the real cameras (see _adapt_noise).
    noise_adapt_rate: float = 0.1
    noise_min_samples: int = 6
    noise_scale_min: float = 1.0  # detector_sigma_px is a floor: only ever widen
    noise_scale_max: float = 4.0
    noise_dead_zone: float = 1.5
    noise_freeze_shift_cm: float = 8.0  # no learning while the squad changes pace (step-off, halt, turn)
    # Squad-wide motion compensation (see _group_compensate).
    group_min_tracks: int = 5
    group_search_cm: float = 60.0
    group_min_shift_cm: float = 2.0
    # Duplicate tracks of one cadet (noisy views from different cameras) are merged when
    # they stay this close for merge_seconds and no camera ever saw them as two people.
    merge_cm: float = 40.0
    merge_max_cm: float = 55.0  # beyond this never merge (closest file interval is ~60 cm)
    merge_seconds: float = 0.6
    distinct_memory_s: float = 5.0  # how long "seen as two people by one camera" is remembered
    # A leftover detection inside this many sigmas of an existing track is a noisy view of
    # that cadet, not a new person (scales the birth exclusion with measurement error).
    birth_gate_sigmas: float = 2.0
    max_speed_cm_s: float = 400.0  # clamp; quick march is ~150 cm/s


@dataclass(slots=True)
class _Measurement:
    z: np.ndarray  # floor position, cm
    R: np.ndarray  # 2x2 covariance, cm^2
    det: CameraDetection


class MultiCameraTracker:
    def __init__(self, cameras: dict[int, GroundPlaneMapper], config: TrackerConfig | None = None) -> None:
        for cam_id, mapper in cameras.items():
            if not mapper.is_ready:
                raise ValueError(f"Camera {cam_id} has no floor calibration")
        self.cameras = cameras
        self.config = config or TrackerConfig()
        self.tracks: list[GlobalTrack] = []
        self._next_id = 1  # public IDs are handed out only when a track is confirmed
        self._distinct: dict[tuple[int, int], float] = {}  # pair of tracks -> last time one camera saw both
        self._close_since: dict[tuple[int, int], float] = {}  # pair of tracks -> since when they overlap
        self.merges = 0
        # Learned correction of detector_sigma_px: the pose model is noisier on some
        # cameras, lighting and distances than assumed (see _adapt_noise).
        self.noise_scale = 1.0
        self._group_shift = 0.0  # size of the last squad-wide correction (cm)

    # ------------------------------------------------------------------ public

    @property
    def confirmed_tracks(self) -> list[GlobalTrack]:
        return [t for t in self.tracks if t.state == TrackState.CONFIRMED]

    def update(self, detections: list[CameraDetection], timestamp: float) -> list[GlobalTrack]:
        """Feed all cameras' detections for one synchronized time step."""
        cfg = self.config
        for track in self.tracks:
            track.views = {}
        meas = self._project(detections)

        active = [t for t in self.tracks if t.state != TrackState.LOST]
        predicted = self._group_compensate(active, [self._predict(t, timestamp) for t in active], meas)

        # 1. Per camera, assign its detections to tracks (one-to-one), in two rounds:
        #    confirmed cadets first, then tentative tracks get what is left. A young
        #    duplicate can then never take a cadet's detection away from the real track.
        assigned: dict[int, list[_Measurement]] = {}
        leftovers: list[_Measurement] = []
        by_camera: dict[int, list[_Measurement]] = {}
        for m in meas:
            by_camera.setdefault(m.det.camera_id, []).append(m)
        rounds = [
            [i for i, t in enumerate(active) if t.state == TrackState.CONFIRMED],
            [i for i, t in enumerate(active) if t.state != TrackState.CONFIRMED],
        ]
        for cam_meas in by_camera.values():
            remaining = list(range(len(cam_meas)))
            for rows in rounds:
                if not rows or not remaining:
                    continue
                sub_pred = [predicted[i] for i in rows]
                sub_meas = [cam_meas[j] for j in remaining]
                cost = _mahalanobis_cost(sub_pred, sub_meas) / cfg.gate_sigmas
                # Hard Euclidean caps, so a vague measurement or a young track with a
                # large covariance cannot pull in detections from far away.
                euclid = np.linalg.norm(
                    np.array([x[:2] for x, _ in sub_pred])[:, None] - np.array([m.z for m in sub_meas])[None], axis=2
                )
                cap = np.array(
                    [cfg.tentative_gate_cm if active[i].state == TrackState.TENTATIVE else cfg.max_gate_cm for i in rows]
                )
                cost[euclid > cap[:, None]] = np.inf
                matches, unmatched = _assign(cost)
                for ri, mi in matches:
                    assigned.setdefault(rows[ri], []).append(sub_meas[mi])
                remaining = [remaining[j] for j in unmatched]
            leftovers.extend(cam_meas[j] for j in remaining)
        self._note_distinct(active, assigned, timestamp)
        self._adapt_noise(active, predicted, assigned)

        # 2. Kalman update with all cameras' measurements fused; age unmatched tracks.
        for ti, track in enumerate(active):
            if ti in assigned:
                z, R = _fuse(assigned[ti])
                self._update(track, predicted[ti], z, R, timestamp, assigned[ti])
            else:
                track.misses += 1
                if track.misses > cfg.max_misses_before_lost:
                    # Confirmed tracks are parked for re-acquisition; tentative ones are
                    # dropped in step 4 because they never reached confirm_hits.
                    track.state = TrackState.LOST
                    track.lost_since = timestamp
                    track.lost_position = track.predict(timestamp, cfg.coast_seconds)
                    track.squad_at_loss = {
                        o.track_id: o.position.copy()
                        for o in self.tracks
                        if o is not track and o.state == TrackState.CONFIRMED
                    }

        # 3. Leftover detections: first try to revive lost tracks, then start new ones.
        clusters = _cluster_across_cameras(leftovers, cfg.new_track_cluster_cm, cfg.gate_sigmas, cfg.max_cluster_cm)
        fused = [_fuse(c) for c in clusters]
        lost = [t for t in self.tracks if t.state == TrackState.LOST and t.hits >= cfg.confirm_hits]
        if lost and clusters:
            centres = np.array([z for z, _ in fused])
            lost_pos = np.array([self._predict_lost(t, timestamp) for t in lost])
            dist = np.linalg.norm(lost_pos[:, None] - centres[None], axis=2)
            sigma = np.array([np.sqrt(np.linalg.eigvalsh(R).max()) for _, R in fused])
            gate = np.clip(cfg.gate_sigmas * sigma, cfg.lost_gate_cm, 2 * cfg.lost_gate_cm)
            revived, remaining = _assign(dist / gate[None, :])
        else:
            revived, remaining = [], list(range(len(clusters)))
        for li, ci in revived:
            track = lost[li]
            track.state = TrackState.CONFIRMED
            track.lost_since = None
            self._restart(track, *fused[ci], timestamp, clusters[ci])

        occupied = np.array([t.position for t in self.tracks if t.state != TrackState.LOST]).reshape(-1, 2)
        still_lost = [t for t in self.tracks if t.state == TrackState.LOST and t.hits >= cfg.confirm_hits]
        lost_spots = np.array([self._predict_lost(t, timestamp) for t in still_lost]).reshape(-1, 2)
        for ci in remaining:
            z, R = fused[ci]
            if len(occupied):
                sigma = float(np.sqrt(np.linalg.eigvalsh(R).max()))
                radius = max(cfg.birth_exclusion_cm, min(cfg.birth_gate_sigmas * sigma, cfg.lost_gate_cm))
                if np.min(np.linalg.norm(occupied - z, axis=1)) < radius:
                    continue  # a noisy view of a cadet who already has a track
            if len(lost_spots) and np.min(np.linalg.norm(lost_spots - z, axis=1)) < cfg.lost_gate_cm:
                continue  # where a lost cadet is expected: wait to revive them, not a new ID
            if len({m.det.camera_id for m in clusters[ci]}) >= cfg.min_cameras_for_birth:
                self._birth(z, R, timestamp, clusters[ci])

        # 4. Drop tentative duplicates, merge confirmed duplicates, drop tracks that never
        #    confirmed and long-lost tracks.
        self._drop_shadow_tracks()
        self._merge_duplicates(timestamp)
        self.tracks = [
            t
            for t in self.tracks
            if not (
                t.state == TrackState.LOST
                and (t.hits < cfg.confirm_hits or timestamp - (t.lost_since or timestamp) > cfg.max_lost_seconds)
            )
        ]
        return self.confirmed_tracks

    def assign_roster(self, names_by_slot: dict[str, str], ranks: int) -> dict[str, int]:
        """Roll call: label confirmed tracks by formation slot and attach cadet names.

        Slots are "R<rank>-F<file>": rank 1 is the rank nearest the front of the
        floor (smallest y), file 1 is the right marker (smallest x). Call this once
        the squad has fallen in; names then stay with the track IDs for the rest of
        the session, wherever the cadets move.
        """
        tracks = self.confirmed_tracks
        if not tracks:
            return {}
        order = np.argsort([t.position[1] for t in tracks])
        per_rank = int(np.ceil(len(tracks) / ranks))
        mapping: dict[str, int] = {}
        for r in range(ranks):
            members = sorted((tracks[i] for i in order[r * per_rank : (r + 1) * per_rank]), key=lambda t: t.position[0])
            for f, track in enumerate(members, start=1):
                slot = f"R{r + 1}-F{f}"
                track.slot = slot
                track.cadet_name = names_by_slot.get(slot)
                mapping[slot] = track.track_id
        return mapping

    # ----------------------------------------------------------------- private

    def _project(self, detections: list[CameraDetection]) -> list[_Measurement]:
        """Floor position (cm) of each detection with its 2x2 error covariance."""
        cfg = self.config
        out: list[_Measurement | None] = [None] * len(detections)  # keeps caller's order
        by_camera: dict[int, list[int]] = {}
        for i, det in enumerate(detections):
            by_camera.setdefault(det.camera_id, []).append(i)
        for cam_id, idxs in by_camera.items():
            mapper = self.cameras[cam_id]
            px = np.array([detections[i].foot_px for i in idxs], dtype=float)
            base = mapper.transform_points(px)
            jx = mapper.transform_points(px + [1.0, 0.0]) - base  # d(floor)/d(pixel x)
            jy = mapper.transform_points(px + [0.0, 1.0]) - base  # d(floor)/d(pixel y)
            for k, i in enumerate(idxs):
                J = np.column_stack([jx[k], jy[k]])
                conf = max(detections[i].confidence, 0.05)
                R = ((cfg.detector_sigma_px * self.noise_scale) ** 2 / conf) * (J @ J.T) + np.eye(2) * cfg.floor_sigma_cm**2
                out[i] = _Measurement(base[k], R, detections[i])
        roi = cfg.floor_roi
        return [
            m
            for m in out
            if m is not None
            and np.all(np.isfinite(m.z))
            and np.sqrt(np.linalg.eigvalsh(m.R).max()) <= cfg.max_measurement_sigma_cm
            and (roi is None or (roi[0] <= m.z[0] <= roi[2] and roi[1] <= m.z[1] <= roi[3]))
        ]

    def _predict_lost(self, track: GlobalTrack, t: float) -> np.ndarray:
        """Where a cadet nobody can see is now.

        In drill the squad moves together, so the best guess is that the hidden
        cadet moved like their visible neighbours since the loss (if the squad
        halted, so did they). Falls back to coasting on the last velocity.
        """
        if track.lost_position is not None and track.squad_at_loss:
            now = {o.track_id: o.position for o in self.tracks if o.state == TrackState.CONFIRMED}
            common = [tid for tid in track.squad_at_loss if tid in now]
            if len(common) >= 3:
                shift = np.median([now[tid] - track.squad_at_loss[tid] for tid in common], axis=0)
                return track.lost_position + shift
        return track.predict(t, self.config.coast_seconds)

    def _predict(self, track: GlobalTrack, t: float) -> tuple[np.ndarray, np.ndarray]:
        """Kalman prediction: (state, covariance) at time t."""
        cfg = self.config
        dt = min(max(t - track.last_update, 0.0), cfg.coast_seconds)
        F = np.eye(4)
        F[0, 2] = F[1, 3] = dt
        g = np.array([0.5 * dt * dt, dt])
        q = np.outer(g, g) * cfg.accel_sigma_cm_s2**2
        Q = np.zeros((4, 4))
        Q[np.ix_([0, 2], [0, 2])] = q
        Q[np.ix_([1, 3], [1, 3])] = q
        x = F @ np.concatenate([track.position, track.velocity])
        return x, F @ track.cov @ F.T + Q

    def _update(
        self, track: GlobalTrack, prior: tuple[np.ndarray, np.ndarray], z: np.ndarray, R: np.ndarray, t: float, used
    ) -> None:
        x, P = prior
        H = np.eye(2, 4)
        S = H @ P @ H.T + R
        K = P @ H.T @ np.linalg.inv(S)
        x = x + K @ (z - H @ x)
        track.cov = (np.eye(4) - K @ H) @ P
        track.position, track.velocity = x[:2], x[2:]
        speed = np.linalg.norm(track.velocity)
        if speed > self.config.max_speed_cm_s:
            track.velocity = track.velocity * (self.config.max_speed_cm_s / speed)
        self._hit(track, t, used)

    def _adapt_noise(
        self, active: list[GlobalTrack], predicted: list[tuple[np.ndarray, np.ndarray]], assigned: dict[int, list[_Measurement]]
    ) -> None:
        """Learn how noisy the detector really is from how well detections fit tracks.

        For a correctly modelled detector the squared normalised innovation of a
        matched detection follows a chi-square law with 2 degrees of freedom (median
        1.386). If cadets' detections scatter more than assumed the median is larger,
        so the assumed pixel noise is raised (and lowered when it is smaller). Gates
        and births then fit the real cameras instead of a fixed guess."""
        cfg = self.config
        if self._group_shift >= cfg.noise_freeze_shift_cm:
            return  # the squad is changing pace: residuals are motion, not detector noise
        nis = []
        for i, ms in assigned.items():
            if active[i].state != TrackState.CONFIRMED or active[i].misses:
                continue
            x, P = predicted[i]
            for m in ms:
                r = m.z - x[:2]
                nis.append(float(r @ np.linalg.solve(P[:2, :2] + m.R, r)))
        if len(nis) < cfg.noise_min_samples:
            return
        ratio = float(np.median(nis)) / 1.386
        if 1.0 / cfg.noise_dead_zone < ratio < cfg.noise_dead_zone:
            return  # close enough: small mismatches are motion-model error, not detector noise
        step = float(np.clip(ratio, 0.5, 2.0)) ** (0.5 * cfg.noise_adapt_rate)
        self.noise_scale = float(np.clip(self.noise_scale * step, cfg.noise_scale_min, cfg.noise_scale_max))

    def _group_compensate(
        self, active: list[GlobalTrack], predicted: list[tuple[np.ndarray, np.ndarray]], meas: list[_Measurement]
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        """Shift every prediction by the squad's common, unpredicted movement.

        A squad steps off, halts and turns about together, faster than any single
        track's filter can follow, and most cadets are seen by one camera only. The
        median offset from each confirmed cadet's prediction to their nearest
        detection is that common movement (neighbours' detections and noise cancel
        out in the median), so adding it keeps every track on its cadet."""
        cfg = self.config
        self._group_shift = 0.0
        conf = [i for i, t in enumerate(active) if t.state == TrackState.CONFIRMED]
        if len(conf) < cfg.group_min_tracks or not meas:
            return predicted
        zs = np.array([m.z for m in meas])
        offsets = []
        for i in conf:
            d = zs - predicted[i][0][:2]
            n = np.linalg.norm(d, axis=1)
            k = int(np.argmin(n))
            if n[k] <= cfg.group_search_cm:
                offsets.append(d[k])
        if len(offsets) < cfg.group_min_tracks:
            return predicted
        shift = np.median(offsets, axis=0)
        self._group_shift = float(np.linalg.norm(shift))
        if np.linalg.norm(shift) < cfg.group_min_shift_cm:
            return predicted
        out = []
        for x, P in predicted:
            x = x.copy()
            x[:2] += shift
            out.append((x, P))
        return out

    def _squad_velocity(self) -> np.ndarray:
        """How the squad as a whole is moving: the median velocity of cadets seen now.

        In drill everyone moves together, so a cadet who has just been found again (or
        just appeared) is best assumed to move with the squad, not to stand still."""
        moving = [t.velocity for t in self.tracks if t.state == TrackState.CONFIRMED and t.misses == 0]
        return np.median(moving, axis=0) if len(moving) >= 3 else np.zeros(2)

    def _restart(self, track: GlobalTrack, z: np.ndarray, R: np.ndarray, t: float, used) -> None:
        """Re-acquired after being lost: restart the filter at the fresh measurement."""
        track.position, track.velocity = z.copy(), self._squad_velocity()
        track.cov = _initial_cov(R)
        track.lost_position = track.squad_at_loss = None
        self._hit(track, t, used)

    def _birth(self, z: np.ndarray, R: np.ndarray, t: float, used) -> None:
        track = GlobalTrack(track_id=0, position=z.copy(), velocity=self._squad_velocity(), cov=_initial_cov(R), last_update=t)
        track.views = {m.det.camera_id: m.det.index for m in used}
        self.tracks.append(track)

    def _hit(self, track: GlobalTrack, t: float, used: list[_Measurement]) -> None:
        track.last_update = t
        track.hits += 1
        track.misses = 0
        track.views = {m.det.camera_id: m.det.index for m in used}
        if track.state == TrackState.TENTATIVE and track.hits >= self.config.confirm_hits:
            track.state = TrackState.CONFIRMED
            track.track_id = self._next_id
            self._next_id += 1

    def _note_distinct(self, active: list[GlobalTrack], assigned: dict[int, list[_Measurement]], t: float) -> None:
        """Remember pairs of tracks that one camera saw as two separate people at once.

        That is proof they are two cadets, however close their floor estimates get."""
        by_cam: dict[int, list[int]] = {}
        for ti, ms in assigned.items():
            if active[ti].state != TrackState.CONFIRMED:
                continue
            for m in ms:
                by_cam.setdefault(m.det.camera_id, []).append(active[ti].track_id)
        for ids in by_cam.values():
            ids = sorted(ids)
            for a in range(len(ids)):
                for b in range(a + 1, len(ids)):
                    self._distinct[(ids[a], ids[b])] = t

    def _merge_duplicates(self, t: float) -> None:
        """Merge two confirmed tracks that are one cadet seen twice.

        Noisy cameras can put the same cadet at two floor positions far enough apart
        to start a second track. Such twins sit on top of each other and no camera
        ever sees two people there. Real neighbours stand 60+ cm apart and are seen
        side by side, so they are never merged. The older ID (and its name) is kept."""
        cfg = self.config
        conf = [x for x in self.tracks if x.state == TrackState.CONFIRMED]
        close_now: set[tuple[int, int]] = set()
        drop: set[int] = set()
        for i in range(len(conf)):
            for j in range(i + 1, len(conf)):
                a, b = sorted((conf[i], conf[j]), key=lambda x: x.track_id)
                if a.track_id in drop or b.track_id in drop:
                    continue
                r = a.position - b.position
                d = float(np.linalg.norm(r))
                maha = float(np.sqrt(r @ np.linalg.solve(a.cov[:2, :2] + b.cov[:2, :2] + np.eye(2) * 1e-6, r)))
                if d > cfg.merge_max_cm or (d > cfg.merge_cm and maha > cfg.gate_sigmas):
                    continue
                key = (a.track_id, b.track_id)
                close_now.add(key)
                since = self._close_since.setdefault(key, t)
                seen_apart = t - self._distinct.get(key, -np.inf) < cfg.distinct_memory_s
                if seen_apart or t - since < cfg.merge_seconds:
                    continue
                if a.cadet_name is None and b.cadet_name is not None:
                    a.cadet_name, a.slot = b.cadet_name, b.slot
                a.hits += b.hits
                drop.add(b.track_id)
                self.merges += 1
        self._close_since = {k: v for k, v in self._close_since.items() if k in close_now}
        self._distinct = {k: v for k, v in self._distinct.items() if t - v < cfg.distinct_memory_s}
        if drop:
            self.tracks = [x for x in self.tracks if x.state == TrackState.TENTATIVE or x.track_id not in drop]

    def _drop_shadow_tracks(self) -> None:
        """Remove tentative tracks sitting on top of a confirmed cadet.

        Such a track is a stray measurement of that cadet. Two *confirmed* tracks
        are never merged: cadets cannot stand 25 cm apart, but two noisy estimates
        can, and merging them would hand one cadet's identity to another.
        """
        cfg = self.config
        confirmed = np.array([t.position for t in self.tracks if t.state == TrackState.CONFIRMED]).reshape(-1, 2)
        if not len(confirmed):
            return
        self.tracks = [
            t
            for t in self.tracks
            if t.state != TrackState.TENTATIVE
            or np.min(np.linalg.norm(confirmed - t.position, axis=1)) >= cfg.birth_exclusion_cm
        ]


def _initial_cov(R: np.ndarray) -> np.ndarray:
    P = np.diag([0.0, 0.0, 100.0**2, 100.0**2])
    P[:2, :2] = R
    return P


def _fuse(meas: list[_Measurement]) -> tuple[np.ndarray, np.ndarray]:
    """Information-form fusion of several cameras' floor measurements."""
    info = np.zeros((2, 2))
    vec = np.zeros(2)
    for m in meas:
        Ri = np.linalg.inv(m.R)
        info += Ri
        vec += Ri @ m.z
    R = np.linalg.inv(info)
    return R @ vec, R


def _mahalanobis_cost(predicted: list[tuple[np.ndarray, np.ndarray]], meas: list[_Measurement]) -> np.ndarray:
    cost = np.zeros((len(predicted), len(meas)))
    for i, (x, P) in enumerate(predicted):
        for j, m in enumerate(meas):
            r = m.z - x[:2]
            cost[i, j] = np.sqrt(r @ np.linalg.solve(P[:2, :2] + m.R, r))
    return cost


def _assign(cost: np.ndarray) -> tuple[list[tuple[int, int]], list[int]]:
    """Optimal one-to-one assignment; pairs with cost > 1 are not allowed.

    Returns (matches as (row, col), unmatched columns).
    """
    n_rows, n_cols = cost.shape
    if n_cols == 0:
        return [], []
    if n_rows == 0:
        return [], list(range(n_cols))
    _, x, _ = lap.lapjv(cost, extend_cost=True, cost_limit=1.0)
    matches = [(i, int(j)) for i, j in enumerate(x) if j >= 0 and cost[i, j] <= 1.0]
    matched = {j for _, j in matches}
    return matches, [j for j in range(n_cols) if j not in matched]


def _cluster_across_cameras(
    meas: list[_Measurement], radius: float, gate_sigmas: float = 3.0, max_cm: float = 90.0
) -> list[list[_Measurement]]:
    """Greedy grouping of unassigned measurements; at most one per camera per group.

    Two views join when they are within ``radius``, or when their difference is
    explained by their measurement errors (Mahalanobis distance within
    ``gate_sigmas``) and they are less than ``max_cm`` apart: a far camera's depth
    reading can be half a metre off, and must not start a second track."""
    clusters: list[list[_Measurement]] = []
    centres: list[tuple[np.ndarray, np.ndarray]] = []
    for m in sorted(meas, key=lambda m: np.trace(m.R)):  # most precise first
        best, best_score = None, np.inf
        for k, members in enumerate(clusters):
            if any(o.det.camera_id == m.det.camera_id for o in members):
                continue
            z, R = centres[k]
            r = m.z - z
            d = float(np.linalg.norm(r))
            maha = float(np.sqrt(r @ np.linalg.solve(R + m.R, r)))
            if d <= radius or (d <= max_cm and maha <= gate_sigmas):
                if maha < best_score:
                    best, best_score = k, maha
        if best is None:
            clusters.append([m])
            centres.append((m.z.copy(), m.R.copy()))
        else:
            clusters[best].append(m)
            centres[best] = _fuse(clusters[best])
    return clusters
