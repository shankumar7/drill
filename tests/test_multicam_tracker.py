"""Group tracking of a 16-cadet squad across four cameras (simulated)."""

from collections import Counter, defaultdict

import lap
import numpy as np
import pytest

from backend.tracking import MultiCameraTracker, TrackerConfig
from tests.drill_sim import corner_cameras, default_cameras, detect, formation, front_flank_back_cameras

FPS = 15.0
MATCH_CM = 50.0  # a track further than this from its cadet counts as a miss
DRILL_AREA = (-200.0, -200.0, 700.0, 900.0)  # floor cm: squad plus its march lane


def linear_sum_assignment_rows(dist, max_dist):
    """Optimal matching of rows to columns, ignoring pairs further apart than max_dist."""
    _, x, _ = lap.lapjv(dist, extend_cost=True, cost_limit=max_dist)
    pairs = [(i, int(j)) for i, j in enumerate(x) if j >= 0 and dist[i, j] <= max_dist]
    return None, pairs


def run(trajectory, hidden_fn=lambda frame: set(), seed=0, config=None, **detect_kwargs):
    """Run the tracker over a trajectory (frames x cadets x 2) and score identity persistence."""
    rng = np.random.default_rng(seed)
    cams = default_cameras()
    tracker = MultiCameraTracker({c.camera_id: c.calibrate(rng) for c in cams}, config)
    ids_per_cadet: dict[int, list[int]] = defaultdict(list)
    covered = 0
    warmup = int(FPS)  # first second: tracks are being confirmed
    for frame, positions in enumerate(trajectory):
        dets = []
        for cam in cams:
            d, _ = detect(cam, positions, rng, hidden=hidden_fn(frame), **detect_kwargs)
            dets.extend(d)
        tracks = tracker.update(dets, frame / FPS)
        if frame < warmup:
            continue
        # Standard MOT scoring: one-to-one matching of tracks to true cadets per frame.
        visible_now = [c for c in range(len(positions)) if c not in hidden_fn(frame)]
        if not tracks or not visible_now:
            continue
        track_pos = np.array([t.position for t in tracks])
        dist = np.linalg.norm(track_pos[:, None] - positions[visible_now][None], axis=2)
        _, cols = linear_sum_assignment_rows(dist, MATCH_CM)
        for ti, vi in cols:
            ids_per_cadet[visible_now[vi]].append(tracks[ti].track_id)
            covered += 1
    visible = sum(len(trajectory[0]) - len(hidden_fn(f)) for f in range(warmup, len(trajectory)))
    return tracker, ids_per_cadet, covered / visible


def assert_persistent(ids_per_cadet, n_cadets=16):
    assert len(ids_per_cadet) == n_cadets, "every cadet must be tracked"
    owners = {}
    for cadet, ids in ids_per_cadet.items():
        main_id, count = Counter(ids).most_common(1)[0]
        assert count / len(ids) > 0.98, f"cadet {cadet} changed identity: {Counter(ids)}"
        assert main_id not in owners, f"cadets {owners.get(main_id)} and {cadet} share track {main_id}"
        owners[main_id] = cadet


def static(seconds=20.0):
    pos = formation()
    return np.repeat(pos[None], int(seconds * FPS), axis=0)


def quick_march(stand=2.0, march=3.0, halt=4.0):
    """Tej chaal: 30 inch (76 cm) pace at 120 paces/min = 152 cm/s straight ahead.

    Stepping off and halting take about half a second each.
    """
    base = formation()
    frames = []
    offset = 0.0
    for k in range(int((stand + march + halt) * FPS)):
        t = k / FPS
        speed = 152.0 * np.clip(min(t - stand, stand + march - t) / 0.5, 0.0, 1.0)
        offset += speed / FPS
        frames.append(base + [0.0, offset])
    return np.array(frames)


def test_static_squad_of_16_keeps_one_id_each():
    tracker, ids, coverage = run(static())
    assert_persistent(ids)
    assert coverage > 0.97
    assert len(tracker.confirmed_tracks) == 16


def test_quick_march_and_halt_keeps_identities():
    tracker, ids, coverage = run(quick_march())
    assert_persistent(ids)
    assert coverage > 0.95
    assert len(tracker.confirmed_tracks) == 16


def test_cadet_hidden_from_every_camera_is_reacquired_with_same_id():
    # cadet 11 vanishes from all four cameras for 3 seconds
    hidden = lambda f: {11} if 5 * FPS <= f < 8 * FPS else set()
    _, ids, _ = run(static(), hidden_fn=hidden)
    assert_persistent(ids)


def test_cadet_hidden_while_marching_is_reacquired_with_same_id():
    hidden = lambda f: {3} if 5 * FPS <= f < 6 * FPS else set()
    _, ids, _ = run(quick_march(), hidden_fn=hidden)
    assert_persistent(ids)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_robust_to_missed_detections_and_spectators(seed):
    # 15% missed detections per camera and three spectators / false positives in
    # every view, with the drill area marked out as it will be on the parade ground.
    # (At 10 px foot error, 1080p cameras can no longer separate neighbouring cadets
    # reliably; see README "What the simulations show".)
    config = TrackerConfig(floor_roi=DRILL_AREA)
    _, ids, coverage = run(static(), seed=seed, config=config, miss_rate=0.15, clutter=3)
    assert_persistent(ids)
    assert coverage > 0.95


def test_roll_call_names_follow_cadets_through_march():
    rng = np.random.default_rng(7)
    cams = default_cameras()
    tracker = MultiCameraTracker({c.camera_id: c.calibrate(rng) for c in cams})
    traj = quick_march()
    names = {f"R{r}-F{f}": f"Cadet {r}{f}" for r in (1, 2) for f in range(1, 9)}
    roll_call_frame = int(1.5 * FPS)  # squad still standing still
    for frame, positions in enumerate(traj):
        dets = [d for cam in cams for d in detect(cam, positions, rng)[0]]
        tracker.update(dets, frame / FPS)
        if frame == roll_call_frame:
            tracker.assign_roster(names, ranks=2)
    final = traj[-1]
    for track in tracker.confirmed_tracks:
        cadet = int(np.argmin(np.linalg.norm(final - track.position, axis=1)))
        rank, file_ = divmod(cadet, 8)
        assert track.cadet_name == f"Cadet {rank + 1}{file_ + 1}"


def test_each_track_reports_its_detection_in_every_camera():
    rng = np.random.default_rng(3)
    cams = default_cameras()
    tracker = MultiCameraTracker({c.camera_id: c.calibrate(rng) for c in cams})
    positions = formation()
    for frame in range(30):
        per_cam = {cam.camera_id: detect(cam, positions, rng, miss_rate=0.0, clutter=0) for cam in cams}
        dets = [d for cam_dets, _ in per_cam.values() for d in cam_dets]
        tracks = tracker.update(dets, frame / 15.0)
    for track in tracks:
        truth = int(np.argmin(np.linalg.norm(positions - track.position, axis=1)))
        assert track.views, "a confirmed track must be seen by at least one camera"
        for cam_id, det_index in track.views.items():
            assert per_cam[cam_id][1][det_index] == truth


def cameras_per_cadet(cams):
    rng = np.random.default_rng(0)
    seen = np.zeros(16, int)
    for cam in cams:
        _, truth = detect(cam, formation(), rng, pixel_noise=0, miss_rate=0, clutter=0)
        for cadet in truth:
            seen[cadet] += 1
    return seen


def test_corner_layout_sees_every_cadet_from_at_least_two_cameras():
    assert cameras_per_cadet(corner_cameras()).min() >= 2


def test_front_flank_back_layout_leaves_most_cadets_with_one_camera():
    # Documents why the corner layout is recommended: in front/side/back views the
    # ranks and files hide each other.
    seen = cameras_per_cadet(front_flank_back_cameras())
    assert (seen == 1).sum() >= 12
