"""Compare camera layouts for tracking a 16-cadet squad (simulation).

For each layout and pose-model foot-point error, runs the multi-camera tracker
on a squad standing still (20 s) and on quick march with halt (9 s), with 15%
missed detections and three spectators per camera, and reports how often a
cadet's ID changed (standard one-to-one MOT matching per frame).

    python scripts/compare_camera_layouts.py
"""

import os
import sys

import lap
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.tracking import MultiCameraTracker, TrackerConfig  # noqa: E402
from tests.drill_sim import corner_cameras, detect, formation, front_flank_back_cameras  # noqa: E402
from tests.test_multicam_tracker import DRILL_AREA, FPS, quick_march, static  # noqa: E402

SEEDS = range(4)


def id_switches(trajectory, cams, seed, pixel_error):
    rng = np.random.default_rng(seed)
    config = TrackerConfig(detector_sigma_px=pixel_error, floor_roi=DRILL_AREA)
    tracker = MultiCameraTracker({c.camera_id: c.calibrate(rng) for c in cams}, config)
    owner, switches = {}, 0
    for frame, positions in enumerate(trajectory):
        dets = [d for cam in cams for d in detect(cam, positions, rng, pixel_noise=pixel_error, miss_rate=0.15, clutter=3)[0]]
        tracks = tracker.update(dets, frame / FPS)
        if frame < FPS or not tracks:
            continue
        dist = np.linalg.norm(np.array([t.position for t in tracks])[:, None] - positions[None], axis=2)
        _, x, _ = lap.lapjv(dist, extend_cost=True, cost_limit=50.0)
        for ti, cadet in enumerate(x):
            if cadet < 0 or dist[ti, cadet] > 50.0:
                continue
            tid = tracks[ti].track_id
            switches += cadet in owner and owner[cadet] != tid
            owner[cadet] = tid
    return switches


def cameras_per_cadet(cams):
    rng = np.random.default_rng(0)
    seen = np.zeros(len(formation()), int)
    for cam in cams:
        for cadet in detect(cam, formation(), rng, pixel_noise=0, miss_rate=0, clutter=0)[1]:
            seen[cadet] += 1
    return seen


def main():
    layouts = {
        "4 corners, 4.5 m poles": corner_cameras,
        "front / flanks / back, 3.5 m poles": front_flank_back_cameras,
    }
    for name, make in layouts.items():
        seen = cameras_per_cadet(make())
        print(f"\n{name}: cameras seeing each cadet min {seen.min()}, mean {seen.mean():.1f}")
        for px in (4, 6, 10):
            s = [id_switches(static(), make(), k, px) for k in SEEDS]
            m = [id_switches(quick_march(), make(), k, px) for k in SEEDS]
            print(f"  foot error {px:2} px   ID switches  standing {s}   marching {m}")


if __name__ == "__main__":
    main()
