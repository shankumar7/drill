"""Benchmark squad tracking on simulated parades (no footage needed).

    python scripts/benchmark_tracking.py

For each scenario (camera layout x drill movement x detector quality) it runs the
multi-camera tracker on a simulated 16-cadet squad and reports, per run:

* IDSW  identity switches: a cadet's track ID changes (the core failure: a name
        would jump to another cadet)
* frag  cadets who were given more than one track ID over the run
* cover share of (cadet, frame) pairs where the cadet's track was within 50 cm
* ghost confirmed tracks that never matched a cadet (spectators, duplicates)
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict

import lap
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.tracking import MultiCameraTracker, TrackerConfig  # noqa: E402
from tests.drill_sim import SQUAD_CENTRE, SimCamera, corner_cameras, detect, formation  # noqa: E402

FPS = 15.0
MATCH_CM = 50.0


def three_cameras(height_cm: float = 300.0) -> list[SimCamera]:
    """The evaluation PC's layout: front, one flank (side) and back."""
    x, y = SQUAD_CENTRE[0], SQUAD_CENTRE[1]
    positions = [(x, y - 1100), (x - 1000, y), (x, y + 1100)]
    return [SimCamera.look_at(i, (px, py, height_cm), SQUAD_CENTRE) for i, (px, py) in enumerate(positions)]


# ---------------------------------------------------------------- movements
def _ramp(t, start, end, ramp=0.5):
    return float(np.clip(min(t - start, end - t) / ramp, 0.0, 1.0))


def static(base, seconds=12.0):
    return np.repeat(base[None], int(seconds * FPS), axis=0)


def quick_march(base, stand=2.0, march=4.0, halt=3.0):
    frames, off = [], 0.0
    for k in range(int((stand + march + halt) * FPS)):
        off += 152.0 * _ramp(k / FPS, stand, stand + march) / FPS
        frames.append(base + [0.0, off])
    return np.array(frames)


def about_turn(base, stand=2.0, march=3.0, turn=1.0, back=3.0, halt=2.0):
    """March forward, about turn on the move, march back, halt."""
    frames, off = [], 0.0
    total = stand + march + turn + back + halt
    for k in range(int(total * FPS)):
        t = k / FPS
        if t < stand:
            v = 0.0
        elif t < stand + march:
            v = 152.0 * min((t - stand) / 0.5, 1.0)
        elif t < stand + march + turn:
            v = 0.0
        elif t < stand + march + turn + back:
            v = -152.0 * min((t - stand - march - turn) / 0.5, 1.0)
        else:
            v = 0.0
        off += v / FPS
        frames.append(base + [0.0, off])
    return np.array(frames)


def right_turn_march(base, stand=2.0, march=4.0, halt=2.0):
    """Right turn at the halt: ranks become files; then march off to the right (+x).

    Every cadet turns on the spot, so the formation's long axis now points along the
    march: cadets close behind each other is where trackers swap identities."""
    frames, off = [], 0.0
    for k in range(int((stand + march + halt) * FPS)):
        off += 152.0 * _ramp(k / FPS, stand, stand + march) / FPS
        frames.append(base + [off, 0.0])
    return np.array(frames)


def mark_time_shuffle(base, seconds=10.0, sway_cm=8.0, seed=3):
    """Standing squad that sways and steps in place (realistic jitter of the feet)."""
    rng = np.random.default_rng(seed)
    n = int(seconds * FPS)
    walk = np.cumsum(rng.normal(0, 1.0, (n, len(base), 2)), axis=0)
    walk = np.clip(walk, -sway_cm, sway_cm)
    return base[None] + walk


SCENARIOS = {
    "static": static,
    "quick march + halt": quick_march,
    "about turn": about_turn,
    "right turn + march": right_turn_march,
    "sway in place": mark_time_shuffle,
}


def run(cams, trajectory, seed, config=None, pixel_noise=6.0, miss_rate=0.08, clutter=1, hide=None):
    rng = np.random.default_rng(seed)
    tracker = MultiCameraTracker({c.camera_id: c.calibrate(rng) for c in cams}, config)
    ids = defaultdict(list)
    covered = visible = 0
    matched_tracks: set[int] = set()
    all_tracks: set[int] = set()
    warm = int(FPS)
    for f, pos in enumerate(trajectory):
        hidden = hide(f) if hide else set()
        dets = []
        for cam in cams:
            d, _ = detect(cam, pos, rng, hidden=hidden, pixel_noise=pixel_noise, miss_rate=miss_rate, clutter=clutter)
            for k, x in enumerate(d):
                x.index = len(dets) + k
            dets.extend(d)
        tracks = tracker.update(dets, f / FPS)
        if f < warm:
            continue
        all_tracks.update(t.track_id for t in tracks)
        vis = [c for c in range(len(pos)) if c not in hidden]
        visible += len(vis)
        if not tracks or not vis:
            continue
        tp = np.array([t.position for t in tracks])
        dist = np.linalg.norm(tp[:, None] - pos[vis][None], axis=2)
        _, x, _ = lap.lapjv(dist, extend_cost=True, cost_limit=MATCH_CM)
        for ti, vi in enumerate(x):
            if vi >= 0 and dist[ti, vi] <= MATCH_CM:
                ids[vis[vi]].append(tracks[ti].track_id)
                matched_tracks.add(tracks[ti].track_id)
                covered += 1
    idsw = sum(sum(a != b for a, b in zip(seq, seq[1:])) for seq in ids.values())
    frag = sum(len(set(seq)) > 1 for seq in ids.values())
    return idsw, frag, covered / max(visible, 1), len(all_tracks - matched_tracks)


def benchmark(config_factory=lambda: None, seeds=(0, 1, 2), verbose=True):
    layouts = {"3 cams (front/side/back)": three_cameras, "4 corner cams": corner_cameras}
    qualities = {"normal": dict(pixel_noise=6.0, miss_rate=0.08, clutter=1), "hard": dict(pixel_noise=12.0, miss_rate=0.2, clutter=3)}
    formations = {"2x8": formation(2, 8), "3x6 close": formation(3, 6, interval_cm=60.0, rank_gap_cm=90.0)}
    totals = np.zeros(4)
    rows = []
    for lname, layout in layouts.items():
        for fname, base in formations.items():
            for sname, scen in SCENARIOS.items():
                for qname, q in qualities.items():
                    agg = np.zeros(4)
                    for seed in seeds:
                        agg += run(layout(), scen(base), seed, config_factory(), **q)
                    agg[2] /= len(seeds)
                    totals += [agg[0], agg[1], agg[2], agg[3]]
                    rows.append((lname, fname, sname, qname, *agg))
    n = len(rows)
    if verbose:
        print(f"{'layout':26} {'squad':10} {'movement':20} {'detector':8} {'IDSW':>5} {'frag':>5} {'cover':>6} {'ghost':>5}")
        for r in rows:
            print(f"{r[0]:26} {r[1]:10} {r[2]:20} {r[3]:8} {r[4]:5.0f} {r[5]:5.0f} {r[6]:6.1%} {r[7]:5.0f}")
        print(f"TOTAL ({n} scenarios x {len(seeds)} seeds): IDSW {totals[0]:.0f}, fragmented cadets {totals[1]:.0f}, "
              f"mean cover {totals[2] / n:.1%}, ghost tracks {totals[3]:.0f}")
    return totals, rows


if __name__ == "__main__":
    benchmark()
