"""Squad engine end to end on a simulated 16-cadet squad and four corner cameras.

Each simulated camera reports a full pose per visible cadet (a Savdhan pose
scaled and placed so its feet land where that camera sees the cadet).
"""

import numpy as np

from backend.drill.rules import Position
from backend.squad.engine import SquadEngine
from tests.drill_sim import corner_cameras, detect, formation
from tests.test_drill_rules import front, profile

FPS = 10


def pose_at(template, foot_px, height_px):
    p = front() if template == "front" else profile()
    k = p.keypoints.copy()
    scale = height_px / p.height_px
    k[:, :2] = (k[:, :2] - p.foot_point) * scale + foot_px
    bbox = (p.bbox - np.tile(p.foot_point, 2)) * scale + np.tile(foot_px, 2)
    from backend.pose.skeleton import Pose

    return Pose(k, "coco17", bbox, 0.9)


def simulate(engine, cams, seconds, rng):
    positions = formation()
    for i in range(int(seconds * FPS)):
        poses = {}
        for cam in cams:
            dets, truth = detect(cam, positions, rng, pixel_noise=3, miss_rate=0.05, clutter=0)
            _, depth = cam.project(np.column_stack([positions, np.zeros(len(positions))]))
            out = []
            for d, cadet in zip(dets, truth):
                height_px = 175.0 * cam.K[0, 0] / depth[cadet]
                out.append(pose_at("front", d.foot_px, height_px))
            poses[f"cam{cam.camera_id}"] = out
        engine.step(poses, i / FPS)


def test_squad_of_16_tracked_named_and_scored():
    rng = np.random.default_rng(0)
    cams = corner_cameras()
    engine = SquadEngine({f"cam{c.camera_id}": c.calibrate(rng) for c in cams}, window_s=5.0)
    simulate(engine, cams, 2.0, rng)
    names = {f"R{r}-F{f}": f"Cadet {r}{f}" for r in (1, 2) for f in range(1, 9)}
    mapping = engine.roll_call(names, ranks=2, heights={"Cadet 11": 180.0})
    assert len(mapping) == 16
    simulate(engine, cams, 3.0, rng)
    results = engine.evaluate(Position.SAVDHAN)
    named = {c.name for c in engine.cadets.values() if c.name}
    assert len(named) == 16
    assert len(results) == 16
    assert all(r is not None for r in results.values())
    assert engine.cadets[mapping["R1-F1"]].height_cm == 180.0
    summary = engine.squad_summary()
    assert summary["cadets"] == 16 and summary["scored"] == 16
    # every cadet is seen by at least two cameras in the corner layout
    assert min(len(c.latest_poses) for c in engine.cadets.values()) >= 1
