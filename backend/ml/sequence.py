"""Pose-only inputs. One sample per camera and annotated phase."""
import numpy as np
from backend.pose.skeleton import HALPE26
from backend.drill.features import compute
from backend.drill.rules import RULES, Position
from backend.drill.take import EXPECTED_POSITION
from .dataset import DRILLS, FAULTS, VIEWS

FEATURES = sorted({r.feature for rules in RULES.values() for r in rules if r.feature})
MOVEMENT = ("step_seconds", "pace_cm", "turn_degrees")
SCALE = np.array([1, 100, 180])
D = len(DRILLS)
F = len(FAULTS)


def swap(name):
    for a, b in (("left", "right"), ("Dayne", "Bayne")):
        if a in name or b in name:
            return name.replace(a, "@").replace(b, a).replace("@", b)
    return name


def samples(observations):
    for view in VIEWS:
        rows = sorted((o for o in observations if o.view == view and o.pose.schema == "halpe26"
                       and o.pose.has("left_hip", "right_hip") and o.pose.height_px > 1), key=lambda o: o.t)
        if len(rows) < 6:
            continue
        times = np.array([o.t for o in rows])
        index = np.searchsorted(times, np.linspace(times[0], times[-1], 48))
        frames, features = [], []
        for i in index:
            p = rows[i].pose
            k = p.keypoints.copy()
            k[:, :2] = (k[:, :2] - p.mid("left_hip", "right_hip")) / p.height_px
            k[k[:, 2] < .4] = 0
            frames.append(k)
            values = compute(p)
            features.append([values.get(name, -999) for name in FEATURES])
        context = [times[-1] - times[0], *[float(v == view) for v in VIEWS]]
        seq = np.column_stack((np.array(frames).reshape(48, -1), np.tile(context, (48, 1))))
        stats = [np.percentile(window, [10, 50, 90], axis=0).flatten() for window in np.array_split(features, 3)]
        if np.isfinite(seq).all():
            yield seq.astype("float32"), np.concatenate([*stats, context])


def target(drill, meta):
    y = np.full(D + F + 4, np.nan, dtype="float32")
    y[:D] = np.eye(D)[DRILLS.index(drill)]
    if meta.get("label") in ("correct", "incorrect"):
        y[D] = meta["label"] == "correct"
        if y[D] or meta.get("faults"):
            position = EXPECTED_POSITION.get(drill.lower())
            applicable = {r.id for r in RULES.get(position, ())}
            if position == Position.TEJ_CHAAL:
                applicable.update(("cadence", "pace_length", "arm_swing_forward"))
            if position == Position.DHIRE_CHAAL:
                applicable.update(("cadence_slow", "pace_length", "arms_still_slow_march"))
            tags = meta.get("faults", [])
            y[D+1:D+1+F] = [1 if k in tags else 0 if k in applicable else np.nan for k in FAULTS]
    y[-3:] = np.array([meta.get(k, np.nan) for k in MOVEMENT]) / SCALE
    return y


def augment(x, y, rng):
    x, y = x.copy(), y.copy()
    k = x[:, :78].reshape(-1, 26, 3)
    drill = DRILLS[y[:D].argmax()]
    # A reflected right-hand salute is invalid. Never train it as a correct salute.
    if "Salute" not in drill and rng.random() < .5:
        k[:] = k[:, [HALPE26.index(swap(n)) for n in HALPE26]]
        k[:, :, 0] *= -1
        y[:D] = y[[DRILLS.index(swap(n)) for n in DRILLS]]
        ids = list(FAULTS)
        y[D+1:D+1+F] = [y[D+1+ids.index(swap(n))] if swap(n) in ids else np.nan for n in ids]
        y[-1] *= -1
    angle = rng.uniform(-.06, .06)
    c, s = np.cos(angle), np.sin(angle)
    k[:, :, :2] = k[:, :, :2] @ [[c, s], [-s, c]]
    k[rng.random(k.shape[:2]) < .04] = 0
    idx = np.rint(np.linspace(0, 1, len(x)) ** rng.uniform(.9, 1.1) * (len(x)-1)).astype(int)
    return x[idx], y
