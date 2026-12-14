import numpy as np

from backend.identity.lock import TargetLock
from backend.pose.skeleton import HALPE26, Pose


def person(cx: float, scale: float = 1.0, legs: float = 1.0, arms: float = 1.0, shoulders: float = 1.0) -> Pose:
    """A standing halpe26 skeleton centred at x=cx with chosen limb proportions."""
    kp = {n: (cx, 100.0, 0.9) for n in HALPE26}
    top = 100.0

    def put(name, x, y):
        kp[name] = (cx + x * scale, top + y * scale, 0.9)

    put("head", 0, 0); put("nose", 0, 12); put("neck", 0, 25)
    put("left_shoulder", 18 * shoulders, 30); put("right_shoulder", -18 * shoulders, 30)
    put("left_elbow", 20 * shoulders, 30 + 30 * arms); put("right_elbow", -20 * shoulders, 30 + 30 * arms)
    put("left_wrist", 20 * shoulders, 30 + 58 * arms); put("right_wrist", -20 * shoulders, 30 + 58 * arms)
    put("hip", 0, 85); put("left_hip", 10, 85); put("right_hip", -10, 85)
    put("left_knee", 10, 85 + 45 * legs); put("right_knee", -10, 85 + 45 * legs)
    put("left_ankle", 10, 85 + 90 * legs); put("right_ankle", -10, 85 + 90 * legs)
    pts = np.array(list(kp[n] for n in HALPE26))
    bbox = np.array([pts[:, 0].min() - 8, pts[:, 1].min(), pts[:, 0].max() + 8, pts[:, 1].max()])
    return Pose(pts, "halpe26", bbox, 0.9)


IMG = np.full((480, 640, 3), 90, np.uint8)
TARGET = dict(legs=1.0, arms=1.0, shoulders=1.0)
OTHER = dict(legs=1.25, arms=0.8, shoulders=1.4)


def test_locks_the_enrolled_person_and_ignores_others():
    lock = TargetLock()  # no face models: body structure + position
    t = 0.0
    for _ in range(12):  # enrolment: the target stands alone
        assert lock.select("front", IMG, [person(200, **TARGET)], t) is not None
        t += 0.1
    assert lock.enrolled
    # a stranger walks in beside him: the target is still the one returned
    for _ in range(10):
        chosen = lock.select("front", IMG, [person(420, **OTHER), person(205, **TARGET)], t)
        assert chosen is not None and chosen.bbox[0] < 300
        t += 0.1
    # another camera has never seen him: it finds him by body structure, not "the nearest person"
    chosen = lock.select("side", IMG, [person(300, **OTHER), person(250, scale=0.8, **TARGET)], t)
    assert chosen is not None and abs((chosen.bbox[0] + chosen.bbox[2]) / 2 - 250) < 40
    assert lock.select("side", IMG, [person(300, **OTHER)], t + 1.5) is None  # only a stranger in view


def test_reacquires_the_same_person_after_leaving_the_view():
    lock = TargetLock()
    t = 0.0
    for _ in range(12):
        lock.select("front", IMG, [person(200, **TARGET)], t)
        t += 0.1
    assert lock.select("front", IMG, [], t) is None  # walked out of the frame
    t += 3.0  # long enough that position tracking is lost
    # he comes back at a completely different place next to a stranger standing where he was
    chosen = None
    for _ in range(5):
        chosen = lock.select("front", IMG, [person(210, **OTHER), person(500, **TARGET)], t) or chosen
        t += 0.2
    assert chosen is not None and chosen.bbox[0] > 400
