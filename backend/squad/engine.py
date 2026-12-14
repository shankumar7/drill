"""Squad evaluation: every cadet, every camera, persistent identities.

Per time step:
  frames from all calibrated cameras
  -> pose estimation (all people) per camera
  -> foot points projected onto the shared floor
  -> MultiCameraTracker: one persistent ID per cadet across cameras
  -> each cadet's poses from every camera that sees them
  -> per-cadet observation history -> rule evaluation (same rules as single-cadet)

Roll call attaches names to IDs by formation slot once the squad has fallen in.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from backend.calibration.ground_plane import GroundPlaneMapper
from backend.drill.evaluator import Observation, PositionResult, evaluate, main_result
from backend.drill.features import DEFAULT_HEIGHT_CM
from backend.drill.rules import Position
from backend.drill.take import _dedupe
from backend.identity.squad import SquadMemory
from backend.pose.skeleton import Pose
from backend.tracking import CameraDetection, MultiCameraTracker, TrackerConfig


@dataclass
class CadetState:
    track_id: int
    name: str | None = None
    slot: str | None = None
    height_cm: float = DEFAULT_HEIGHT_CM
    floor_xy: np.ndarray = field(default_factory=lambda: np.zeros(2))
    history: deque = field(default_factory=lambda: deque(maxlen=900))  # ~30 s at 30 obs/s
    latest_poses: dict[str, Pose] = field(default_factory=dict)  # camera -> pose this step
    result: PositionResult | None = None
    visible: bool = True  # seen by a camera in the latest step

    @property
    def label(self) -> str:
        return self.name or (self.slot and f"{self.slot}") or f"#{self.track_id}"


class SquadEngine:
    def __init__(
        self,
        calibrations: dict[str, GroundPlaneMapper],
        config: TrackerConfig | None = None,
        window_s: float = 8.0,
        memory: SquadMemory | None = None,
    ) -> None:
        self.camera_ids = {name: i for i, name in enumerate(calibrations)}
        self.camera_names = {i: name for name, i in self.camera_ids.items()}
        self.tracker = MultiCameraTracker({self.camera_ids[n]: m for n, m in calibrations.items()}, config)
        self.cadets: dict[int, CadetState] = {}
        self.window_s = window_s
        self.memory = memory or SquadMemory()
        self.gone: dict[int, CadetState] = {}  # cadets the tracker gave up on: they may come back
        self._new: dict[int, int] = {}  # new IDs still being compared with missing cadets -> tries left
        self.heights: dict[str, float] = {}  # cadet name -> height

    @classmethod
    def from_folder(cls, folder: str | Path, **kwargs) -> "SquadEngine":
        """Load ``<camera>.yaml`` homographies saved by the calibration tool."""
        mappers = {p.stem: GroundPlaneMapper.load(p) for p in sorted(Path(folder).glob("*.yaml"))}
        mappers = {k: m for k, m in mappers.items() if m.is_ready}
        if not mappers:
            raise FileNotFoundError(f"No camera calibrations in {folder}")
        return cls(mappers, **kwargs)

    def step(
        self, poses_by_camera: dict[str, list[Pose]], t: float, images: dict[str, np.ndarray] | None = None
    ) -> list[CadetState]:
        """Feed all cameras' poses for one time step; returns confirmed cadets."""
        detections: list[CameraDetection] = []
        lookup: dict[tuple[int, int], Pose] = {}
        for name, poses in poses_by_camera.items():
            if name not in self.camera_ids:
                continue
            cam = self.camera_ids[name]
            for k, pose in enumerate(_dedupe(poses)):
                detections.append(CameraDetection(cam, pose.foot_point, float(pose.score), k))
                lookup[(cam, k)] = pose
        tracks = self.tracker.update(detections, t)
        if images is not None:
            self._restore_ids(tracks, lookup, images, t)
        alive = set()
        for track in tracks:
            cadet = self.cadets.setdefault(track.track_id, CadetState(track.track_id))
            alive.add(track.track_id)
            cadet.floor_xy = track.position.copy()
            cadet.slot = track.slot or cadet.slot
            if track.cadet_name:
                cadet.name = track.cadet_name
                cadet.height_cm = self.heights.get(track.cadet_name, cadet.height_cm)
            cadet.latest_poses = {}
            for cam, k in track.views.items():
                pose = lookup.get((cam, k))
                if pose is not None:
                    view = self.camera_names[cam]
                    cadet.latest_poses[view] = pose
                    cadet.history.append(Observation(t, view, pose))
            while cadet.history and cadet.history[0].t < t - self.window_s:
                cadet.history.popleft()
        # Cadets whose track the tracker has dropped are gone; cadets it still
        # remembers but no camera sees now are kept, marked out of view.
        known = {t.track_id for t in self.tracker.tracks if t.track_id}
        for track_id in list(self.cadets):
            cadet = self.cadets[track_id]
            if track_id not in known:
                self.gone[track_id] = self.cadets.pop(track_id)
            elif track_id not in alive:
                cadet.visible = False
                cadet.latest_poses = {}
            else:
                cadet.visible = True
        return [self.cadets[i] for i in sorted(alive)]

    def _restore_ids(self, tracks, lookup: dict, images: dict[str, np.ndarray], t: float) -> None:
        """A brand-new ID that looks like a missing cadet gets that cadet's ID and name back."""
        seen = {tr.track_id for tr in tracks if tr.views}
        for track in tracks:
            poses = {self.camera_names[c]: lookup[(c, k)] for c, k in track.views.items() if (c, k) in lookup}
            if not poses:
                continue
            new = track.track_id not in self.cadets and track.track_id not in self.gone
            if new and track.track_id not in self._new:
                self._new[track.track_id] = 20  # try for ~2 s (his face may not show at once)
            tries = self._new.get(track.track_id)
            if tries is None:
                self.memory.learn(track.track_id, poses, images, t)
                continue
            missing = [i for i in [*self.cadets, *self.gone] if i not in seen and i not in self._new]
            old_id = None
            if missing:
                faces, bodies = self.memory.describe(poses, images)
                old_id = self.memory.recognise(faces, bodies, missing)
            if old_id is None:
                self._new[track.track_id] = tries - 1
                if tries <= 1 or not missing:
                    del self._new[track.track_id]  # a genuinely new cadet
                    self.memory.learn(track.track_id, poses, images, t)
                continue
            previous = self.gone.pop(old_id, None) or self.cadets.pop(old_id)
            self.cadets.pop(track.track_id, None)
            del self._new[track.track_id]
            self.tracker.tracks = [x for x in self.tracker.tracks if x is track or x.track_id != old_id]
            track.track_id, track.slot, track.cadet_name = old_id, previous.slot, previous.name
            previous.history.clear()  # judge him on what he does now
            self.cadets[old_id] = previous

    def roll_call(self, names_by_slot: dict[str, str], ranks: int, heights: dict[str, float] | None = None) -> dict[str, int]:
        """Attach names to cadets by formation slot (R1-F1 = front rank, right marker).

        Refuses when the number of cadets on the ground differs from the number
        of names: handing out names in order would then shift every name after
        an absent cadet onto the wrong person.
        """
        present = len(self.tracker.confirmed_tracks)
        if present != len(names_by_slot):
            raise ValueError(
                f"{present} cadets are on the ground but {len(names_by_slot)} names were given. "
                "Mark absent cadets and make sure every cadet is in view, then call the roll again."
            )
        self.heights.update(heights or {})
        mapping = self.tracker.assign_roster(names_by_slot, ranks)
        for slot, track_id in mapping.items():
            cadet = self.cadets.get(track_id)
            if cadet is not None:
                cadet.slot = slot
                cadet.name = names_by_slot.get(slot)
                if cadet.name:
                    cadet.height_cm = self.heights.get(cadet.name, cadet.height_cm)
        return mapping

    def evaluate(self, expected: Position | None, paces_per_min: float = 120) -> dict[int, PositionResult | None]:
        """Score every visible cadet on their recent history."""
        out = {}
        for track_id, cadet in self.cadets.items():
            if not cadet.history:
                continue
            results = evaluate(list(cadet.history), expected, cadet.height_cm, paces_per_min)
            cadet.result = main_result(results, expected)
            out[track_id] = cadet.result
        return out

    def squad_summary(self) -> dict:
        scored = [c.result for c in self.cadets.values() if c.result is not None and c.result.score is not None]
        return {
            "cadets": len(self.cadets),
            "scored": len(scored),
            "passed": sum(r.passed for r in scored),
            "mean_score": float(np.mean([r.score for r in scored])) if scored else None,
        }


def views_per_cadet(engine: SquadEngine) -> dict[int, int]:
    """How many cameras currently see each cadet (for the operator display)."""
    counts: dict[int, int] = defaultdict(int)
    for track_id, cadet in engine.cadets.items():
        counts[track_id] = len(cadet.latest_poses)
    return dict(counts)
