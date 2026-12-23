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


def test_squad_cadet_gets_his_old_id_back_after_returning_elsewhere():
    from types import SimpleNamespace

    from backend.squad.engine import SquadEngine

    class Tracker:
        def __init__(self):
            self.tracks = []

        def update(self, detections, t):
            return list(self.tracks)

    def track(track_id):
        return SimpleNamespace(track_id=track_id, position=np.zeros(2), slot=None, cadet_name=None, views={0: 0})

    engine = SquadEngine.__new__(SquadEngine)
    from backend.identity.squad import SquadMemory

    engine.memory, engine.gone, engine._new, engine.cadets, engine.heights = SquadMemory(), {}, {}, {}, {}
    engine.camera_ids, engine.camera_names, engine.window_s, engine.tracker = {"front": 0}, {0: "front"}, 8.0, Tracker()
    images = {"front": IMG}

    first = track(1)
    first.cadet_name, first.slot = "Ram", "R1-F1"
    engine.tracker.tracks = [first]
    for i in range(30):
        engine.step({"front": [person(100, **TARGET)]}, i * 0.1, images)
    engine.tracker.tracks = []  # gone long enough that the tracker forgot him
    engine.step({"front": []}, 40.0, images)
    assert 1 in engine.gone and not engine.cadets

    engine.tracker.tracks = [track(2)]  # walks back in somewhere else: the tracker calls him #2
    [cadet] = engine.step({"front": [person(500, **TARGET)]}, 50.0, images)
    assert (cadet.track_id, cadet.name, cadet.slot) == (1, "Ram", "R1-F1")


def test_squad_memory_recognises_by_face_then_body():
    from backend.identity.squad import SquadMemory

    rng = np.random.default_rng(0)
    unit = lambda v: v / np.linalg.norm(v)
    a, b = unit(rng.normal(size=512)), unit(rng.normal(size=512))
    memory = SquadMemory()
    memory.face = {1: [a], 2: [b]}
    assert memory.recognise([unit(a + 0.02 * rng.normal(size=512))], [], [1, 2]) == 1
    assert memory.recognise([unit(rng.normal(size=512))], [], [1, 2]) is None  # a stranger
    from backend.identity import body

    memory.face = {}
    memory.body = {3: [body.signature(person(100, **TARGET))]}
    assert memory.recognise([], [body.signature(person(400, **TARGET))], [3]) == 3
    assert memory.recognise([], [body.signature(person(400, **OTHER))], [3]) is None
    assert memory.recognise([], [body.signature(person(400, **TARGET))], [3, 4]) is None  # two missing: unsure


class _Floor:
    """A calibrated camera: floor (cm) = image x shifted by ``shift``."""

    is_ready = True

    def matches_geometry(self, shape) -> bool:
        return True

    def __init__(self, shift: float) -> None:
        self.shift = shift

    def transform_points(self, pts):
        return np.column_stack([pts[:, 0] - self.shift, np.zeros(len(pts))])


def test_floor_position_picks_the_same_cadet_in_an_uncalibrated_looking_angle():
    lock = TargetLock(floors={"front": _Floor(0), "side": _Floor(100)})
    t = 0.0
    for _ in range(14):  # learned in the front camera, standing at floor x=200
        lock.select("front", IMG, [person(200, **TARGET)], t)
        t += 0.1
    # the side camera sees two people whose builds look nothing like the learned one
    # (another angle); only the floor position says which is him (image x=300 -> floor x=200)
    for _ in range(5):
        lock.select("front", IMG, [person(200, **TARGET)], t)
        chosen = lock.select("side", IMG, [person(520, **OTHER), person(300, **OTHER)], t)
        assert chosen is not None and abs((chosen.bbox[0] + chosen.bbox[2]) / 2 - 300) < 40
        t += 0.1
    assert lock.camera_mode("side") == "locked (floor)"
    # he steps out of the side view: a lone bystander standing elsewhere is not taken for him
    for _ in range(20):  # 2 s in which only the front camera sees him
        lock.select("front", IMG, [person(200, **TARGET)], t)
        t += 0.1
    assert lock.select("side", IMG, [person(600, **TARGET)], t) is None


def test_floor_matching_needs_two_calibrated_cameras():
    assert TargetLock(floors={"front": _Floor(0)}).floors == {}


def signalling(cx: float, hand: str | None, **shape) -> Pose:
    pose = person(cx, **shape)
    if hand:
        pose.keypoints[HALPE26.index(f"{hand}_wrist"), 1] = 80.0  # above the head
    return pose


def test_only_the_person_who_raises_both_hands_in_turn_is_locked():
    lock = TargetLock(signal_view="front")
    t = 0.0

    def step(hand, seconds, view="front"):
        nonlocal t
        out = []
        for _ in range(int(seconds / 0.1)):
            out.append(lock.select(view, IMG, [person(420, **OTHER), signalling(200, hand, **TARGET)], t))
            t += 0.1
        return out

    assert not any(step(None, 2))  # standing there is not enough
    assert not any(step("right", 1.5))  # one hand (e.g. a salute) is not enough
    assert "OTHER" in lock.status()
    assert not any(step(None, 0.5))
    chosen = [p for p in step("left", 1) if p is not None]
    assert chosen and all(p.bbox[0] < 300 for p in chosen)
    step(None, 1.5)
    assert lock.enrolled
    lock.reset()
    assert not any(step(None, 1)) and not lock.enrolled  # re-lock asks for the signal again


def test_hand_signal_copes_with_people_listed_in_any_order():
    from backend.identity.gesture import HandSignal

    signal, people = HandSignal(), [person(200), person(420), person(600)]
    for i in range(6):
        assert signal.update(people[::-1] if i % 2 else people, i * 0.1) is None
    assert len(signal.people) == 3


def test_signal_from_someone_other_than_the_selected_cadet_is_refused(monkeypatch):
    lock = TargetLock(signal_view="front")
    lock._photo = np.ones(4)  # a cadet with a registered photo is selected
    face = {"match": 0.1}
    monkeypatch.setattr(lock, "_face_sim", lambda pose, image: (face["match"], None))
    t = 0.0

    def signal():
        nonlocal t
        out = []
        for hand in [None] * 5 + ["right"] * 10 + [None] * 3 + ["left"] * 10:
            out.append(lock.select("front", IMG, [signalling(200, hand, **TARGET)], t))
            t += 0.1
        return out

    assert not any(signal())  # an instructor demonstrating the signal is not scored as the cadet
    assert "not from the selected cadet" in lock.status()
    face["match"] = 0.7
    assert any(signal())


class KnownFace:
    """Stand-in face model: ``emb`` is the face every picture shows (None: no face visible)."""

    available = True

    def __init__(self, emb):
        self.emb = emb

    def best_face(self, *_args, **_kw):
        return None if self.emb is None else (np.array(self.emb), 1)


def test_someone_taking_his_place_is_neither_learned_nor_judged():
    face = KnownFace([1.0, 0.0])
    lock = TargetLock(face)
    assert lock.enrol_from_photo(IMG)
    for i in range(20):
        assert lock.select("front", IMG, [person(200, **TARGET)], i / 10) is not None
    assert not lock.in_doubt(1.9)
    face.emb = None  # nobody's face is visible any more, and another man stands in the same place
    judged = []
    for i in range(20, 80):
        chosen = lock.select("front", IMG, [person(200, **OTHER)], i / 10)
        if chosen is not None and not lock.in_doubt(i / 10):
            judged.append(i)
    assert judged == [] and lock.take_wrong() == {"front": 2.0}
    assert lock.select("front", IMG, [person(200, **OTHER)], 9) is None


def test_a_face_that_does_not_match_overrules_the_floor_position():
    class Floor:
        is_ready = True

        def matches_geometry(self, _shape):
            return True

        def transform_points(self, points):
            return points

    face = KnownFace([1.0, 0.0])
    lock = TargetLock(face, {"front": Floor(), "side": Floor()})
    lock.enrol_from_photo(IMG)
    assert lock.select("front", IMG, [person(200, **TARGET)], 0) is not None
    face.emb = [0.0, 1.0]
    assert lock.select("side", IMG, [person(200, **OTHER)], 0.1) is None
    face.emb = None  # no face to see: the floor position still finds him
    assert lock.select("front", IMG, [], 0.2) is None
    lock.views["side"].floor_bad_t = -1e9
    assert lock.select("side", IMG, [person(200, **TARGET)], 0.3) is not None


def test_a_man_of_another_build_is_not_joined_to_the_cadets_recording():
    from backend.drill.take import main_subject

    frames = {i: [person(200, **TARGET)] for i in range(100)}
    frames.update({i: [person(490, **OTHER)] for i in range(160, 200)})
    frames.update({i: [person(420, **TARGET)] for i in range(240, 310)})  # he comes back elsewhere
    assert sorted(main_subject(frames, 640)) == [*range(100), *range(240, 310)]
