"""Height measurement checked against cameras whose true geometry is known."""

import cv2
import numpy as np
import pytest

from backend.calibration.ground_plane import GroundPlaneMapper
from backend.calibration.height import CameraGeometry, HeightEstimator, head_and_feet
from backend.pose.skeleton import HALPE26, Pose

W, H, HFOV = 1280, 720, 70.0


def camera(azimuth: float, distance: float = 450.0, height: float = 105.0):
    """A level camera looking at the floor origin; returns a world->pixel projector."""
    centre = np.array([distance * np.sin(azimuth), -distance * np.cos(azimuth), height])
    forward = np.array([-np.sin(azimuth), np.cos(azimuth), 0.0])
    right = np.cross(forward, [0, 0, 1.0])
    rot = np.stack([right, np.cross(forward, right), forward])
    f = (W / 2) / np.tan(np.radians(HFOV) / 2)
    k = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])

    def project(points):
        p = (k @ (rot @ (np.asarray(points, float) - centre).T)).T
        return p[:, :2] / p[:, 2:]

    return project


def mapper_for(project) -> GroundPlaneMapper:
    square = np.array([[-100, -100], [100, -100], [100, 100], [-100, 100]], float)
    clicks = project(np.column_stack([square, np.zeros(4)]))
    return GroundPlaneMapper(cv2.findHomography(clicks, square)[0], width=W, height=H)


def standing(project, x: float, y: float, tall: float) -> Pose:
    head, foot = project([[x, y, tall], [x, y, 0]])
    kp = np.zeros((len(HALPE26), 3))
    for name, frac in (("head", 1.0), ("left_hip", 0.52), ("left_knee", 0.28), ("left_ankle", 0.0), ("left_heel", 0.0),
                       ("right_hip", 0.52), ("right_knee", 0.28), ("right_ankle", 0.0), ("right_heel", 0.0)):  # fmt: skip
        kp[HALPE26.index(name)] = (*(foot + (head - foot) * frac), 0.9)
    return Pose(kp, "halpe26", np.array([foot[0] - 40, head[1], foot[0] + 40, foot[1]]), 0.9)


@pytest.mark.parametrize("azimuth", [0.0, np.pi / 2, np.pi, np.pi / 4])
def test_camera_position_and_height_are_recovered(azimuth):
    project = camera(azimuth)
    geometry = CameraGeometry(mapper_for(project), W, H, HFOV, np.zeros(2))
    assert geometry.height_cm == pytest.approx(105, abs=1)
    assert geometry.distance_to((0, 0)) == pytest.approx(450, abs=3)
    head, foot = project([[30, -20, 176.0], [30, -20, 0]])
    assert geometry.height_of(head, foot) == pytest.approx(176, abs=0.5)


def test_two_cameras_agree_on_the_height_and_ignore_a_bent_knee():
    views = {"front": 0.0, "side": np.pi / 2}
    projectors = {name: camera(a) for name, a in views.items()}
    ruler = HeightEstimator({n: mapper_for(p) for n, p in projectors.items()}, HFOV)
    rng = np.random.default_rng(0)
    for _ in range(40):
        for name, project in projectors.items():
            pose = standing(project, 10, 20, 172.0)
            pose.keypoints[:, :2] += rng.normal(0, 2, (len(HALPE26), 2)) * (pose.keypoints[:, 2:] > 0)
            ruler.add(name, pose, (H, W, 3))
    assert len(ruler.per_camera()) == 2
    assert ruler.height_cm() == pytest.approx(172, abs=1.5)

    crouched = standing(projectors["front"], 0, 0, 172.0)
    crouched.keypoints[HALPE26.index("left_knee"), 0] += 60
    before = len(ruler.samples["front"])
    ruler.add("front", crouched, (H, W, 3))
    assert len(ruler.samples["front"]) == before


def test_calibration_persists_and_rejects_geometry_changes(tmp_path):
    project = camera(0.0)
    mapper = mapper_for(project)
    mapper.width, mapper.height = W, H
    mapper.save(tmp_path / "front.yaml")
    loaded = GroundPlaneMapper.load(tmp_path / "front.yaml")
    assert loaded.width == W and loaded.height == H
    assert loaded.matches_geometry((H, W, 3))
    assert not loaded.matches_geometry((720, 960, 3))


def test_placement_plan_distances():
    from scripts.camera_plan import plan

    p = plan()
    assert p["need_distance"] == pytest.approx(430, abs=1) and p["distance"] >= p["need_distance"]
    assert p["tapes"]["front"]["FR"] == pytest.approx(364.0, abs=0.1)
    assert p["tapes"]["side"]["RR"] == pytest.approx(364.0, abs=0.1)
    assert list(p["cameras"]) == ["front", "side"]


def test_old_or_reoriented_calibrations_are_reported_and_wrong_sizes_not_used():
    from backend.identity.lock import TargetLock

    mapper = mapper_for(camera(0.0))
    assert mapper.problem(0, False) is None
    assert "rotation or mirror" in mapper.problem(180, False) and "rotation or mirror" in mapper.problem(0, True)
    old = GroundPlaneMapper(mapper.homography)
    assert "older version" in old.problem() and old.matches_geometry((480, 640, 3))

    lock = TargetLock(floors={"front": mapper, "side": mapper})
    pose = standing(camera(0.0), 0, 0, 172.0)
    lock._state("front").shape = (H, W, 3)
    assert lock._floor_xy("front", pose) is not None
    lock._state("front").shape = (480, 640, 3)
    assert lock._floor_xy("front", pose) is None


def test_a_camera_that_stops_delivering_pictures_counts_as_offline():
    import threading
    import time

    from backend.media.sources import LiveCameraSource

    source = LiveCameraSource.__new__(LiveCameraSource)
    source._lock, source._offline, source.consecutive_failures = threading.Lock(), False, 0
    source._last_ok = time.monotonic()
    assert source.online
    source._last_ok -= 3.0  # read() is stuck: no error, no frame
    assert not source.online and source.health == "offline"


def test_one_foot_below_the_picture_is_not_measured():
    pose = standing(camera(0.0), 0, 0, 172.0)
    assert head_and_feet(pose, (H, W, 3)) is not None
    pose.keypoints[HALPE26.index("left_heel"), 1] = H + 10  # the middle of both feet is still inside
    assert head_and_feet(pose, (H, W, 3)) is None


def test_a_failed_save_keeps_the_working_calibration(tmp_path, monkeypatch):
    path = tmp_path / "front.yaml"
    mapper = mapper_for(camera(0.0))
    mapper.save(path)
    before = path.read_bytes()

    def full(_data, handle):
        handle.write("homog")
        raise OSError("disk full")

    monkeypatch.setattr("yaml.safe_dump", full)
    with pytest.raises(OSError):
        mapper.save(path)
    assert path.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == ["front.yaml"]


def test_marks_are_only_saved_for_the_camera_they_were_set_on(tmp_path, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.pages import calibration as module
    from desktop.settings import Settings

    page = module.CalibrationPage(Settings())
    picture = np.zeros((480, 640, 3), np.uint8)

    def mark():
        page.set_image(picture)
        for point in ((500, 400), (100, 400), (160, 200), (440, 200)):
            page._clicked(*point)

    page.camera.setCurrentText("front")
    mark()
    page.camera.setCurrentText("side")
    assert app is not None and page.image is None and not page.points and not page.save_btn.isEnabled()
    mark()
    page._save()
    assert [p.name for p in module.calibration_dir().glob("*.yaml")] == ["side.yaml"]
    warned = []
    monkeypatch.setattr(module.QMessageBox, "warning", lambda *a: warned.append(a[-1]))
    monkeypatch.setattr("yaml.safe_dump", lambda *_a: (_ for _ in ()).throw(OSError("disk full")))
    page._save()
    assert warned and GroundPlaneMapper.load(module.calibration_dir() / "side.yaml").is_ready
