"""Desktop app smoke test (runs off-screen)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", reason="Qt system libraries not available")
QtCore = pytest.importorskip("PySide6.QtCore")

from backend.drill.evaluator import evaluate  # noqa: E402
from backend.drill.rules import Position  # noqa: E402
from tests.test_drill_rules import front, hold, profile  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_main_window_shows_result_saves_and_exports(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.main_window import MainWindow
    from desktop.settings import Settings

    window = MainWindow(settings=Settings(instructor="Ustad"))
    cid = window.store.add_cadet("Test Cadet", height_cm=172)
    window.evaluate.refresh_cadets()
    window.evaluate.cadet_box.setCurrentIndex(window.evaluate.cadet_box.findData(cid))
    window.evaluate.position_box.setCurrentIndex(window.evaluate.position_box.findData(Position.SAVDHAN))
    [result] = evaluate(hold(front(), profile()), Position.SAVDHAN)
    window.evaluate._show_result(result)
    window.evaluate._show_result(None)  # nothing in view any more: the last result stays, to be saved
    assert window.evaluate.rules.rowCount() == len(result.rules)
    assert window.evaluate.badge.verdict.text() == "PASS"

    window.evaluate._save()
    assert window.store.results(cid)[0]["passed"]
    window.show_page_named("history")
    assert window.pages.currentWidget() is window.history
    assert window.history.table.rowCount() == 1

    window.history.export_csv_to(str(tmp_path / "results.csv"))
    rows = (tmp_path / "results.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(rows) == 2 and rows[0].startswith("date,cadet,position,score,verdict")
    window.show_page_named("dashboard")
    assert window.dashboard.cards["evaluations"].value.text() == "1"
    assert window.dashboard.cards["pass_rate"].value.text() == "100%"

    pdf = tmp_path / "report.pdf"
    window.evaluate.export_pdf_to(pdf)
    assert pdf.read_bytes()[:4] == b"%PDF"
    window.close()


def test_wrong_position_is_flagged(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.main_window import MainWindow
    from desktop.settings import Settings

    window = MainWindow(settings=Settings())
    window.evaluate.position_box.setCurrentIndex(window.evaluate.position_box.findData(Position.VISHRAM))
    # cadet holds Savdhan although Vishram was commanded
    [result] = evaluate(hold(front(), profile()), Position.VISHRAM)
    window.evaluate._show_result(result)
    assert window.evaluate.badge.verdict.text() == "WRONG POSITION"
    assert "commanded" in window.evaluate.badge.detail.text()
    window.close()


def test_startup_splash_continues_after_failures_and_timeout(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    import time

    from desktop import startup
    from desktop.settings import Settings

    def boom(_settings):
        raise RuntimeError("no GPU")

    monkeypatch.setattr("desktop.workers.get_estimator", boom)
    settings = Settings(coach_ai=False)
    splash = startup.SplashScreen(timeout_ms=20000)
    assert not splash.findChild(QtWidgets.QLabel, "SplashLogo").pixmap().isNull()
    got = []
    splash.finished.connect(got.append)
    splash.start(settings)
    deadline = time.time() + 15
    while not got and time.time() < deadline:
        app.processEvents()
    assert got and got[0].pose_name is None and got[0].warnings  # failure = warning, not a block
    splash.loader.wait(5000)

    # a hung service hits the timeout and startup still proceeds
    import threading

    gate = threading.Event()
    monkeypatch.setattr("desktop.workers.get_estimator", lambda _s: gate.wait(10))
    slow = startup.SplashScreen(timeout_ms=200)
    got2 = []
    slow.finished.connect(got2.append)
    slow.start(settings)
    deadline = time.time() + 5
    while not got2 and time.time() < deadline:
        app.processEvents()
    assert got2 and any("timed out" in w for w in got2[0].warnings)
    gate.set()
    slow.loader.wait(10000)


class IdleLive(QtCore.QObject):
    """Stands in for the camera worker: no test may open this PC's cameras."""

    frames = QtCore.Signal(object)
    result = QtCore.Signal(object)
    status = QtCore.Signal(str)
    failed = QtCore.Signal(str)

    def __init__(self, *args, **kwargs):
        super().__init__()

    def start(self):
        pass

    def set_position(self, position):
        pass

    def stop(self):
        pass

    def wait(self, ms):
        return True

    def isRunning(self):  # noqa: N802
        return False


def test_voice_command_switches_drill(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.pages import evaluate as page_module

    monkeypatch.setattr(page_module, "LiveWorker", IdleLive)
    from desktop.main_window import MainWindow
    from desktop.settings import Settings

    window = MainWindow(settings=Settings(coach_ai=False))
    window._voice_command(__import__("backend.voice", fromlist=["match_command"]).match_command("Vishram"))
    assert window.pages.currentWidget() is window.evaluate
    assert window.evaluate._position().value == "vishram"
    window._voice_command(__import__("backend.voice", fromlist=["match_command"]).match_command("Tham"))


def test_live_mode_follows_the_drill_choice_without_restarting(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from PySide6.QtCore import QObject, Signal

    from desktop.pages import evaluate as page_module
    from desktop.settings import Settings
    from backend.store.db import Store

    started = []

    class FakeLive(QObject):
        frames = Signal(object)
        result = Signal(object)
        status = Signal(str)
        failed = Signal(str)

        def __init__(self, cameras, position, *args, **kwargs):
            super().__init__()
            self.judging, self.stopped = [position], False
            started.append(self)

        def start(self):
            pass

        def set_position(self, position):
            self.judging.append(position)

        def stop(self):
            self.stopped = True

        def wait(self, ms):
            return True

        def isRunning(self):  # noqa: N802
            return False

    monkeypatch.setattr(page_module, "LiveWorker", FakeLive)
    page = page_module.EvaluatePage(Store(tmp_path / "drill.db"), Settings())
    page._toggle_live()
    assert not page.cadet_box.isEnabled()
    page.position_box.setCurrentIndex(page.position_box.findData(Position.SALUTE))
    page.apply_voice_command(Position.VISHRAM, False)
    assert len(started) == 1, "changing drill must keep the same worker, so the cadet stays locked"
    assert started[0].judging[-1] == Position.VISHRAM and Position.SALUTE in started[0].judging
    # a live result scored for no particular cadet cannot be filed under one afterwards
    cid = page.store.add_cadet("Later Choice", height_cm=180)
    page.refresh_cadets()
    page.cadet_box.setCurrentIndex(page.cadet_box.findData(cid))
    [result] = evaluate(hold(front(), profile()), Position.VISHRAM)
    page._show_result(result)
    refused = []
    monkeypatch.setattr(page_module.QMessageBox, "information", lambda *a: refused.append(a[2]))
    page._save()
    assert refused and "before starting live" in refused[0] and not page.store.results(cid)

    page._toggle_live()
    assert page.live is None and started[0].stopped and page.cadet_box.isEnabled()
    page.store.close()


def test_leaving_the_record_page_releases_idle_cameras_but_not_a_recording(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from backend.store.db import Store
    from desktop.pages.record import RecordPage
    from desktop.settings import Settings

    class Recorder:
        def __init__(self, recording):
            self.recording, self.closed = recording, False

        def close(self):
            self.closed = True

    page = RecordPage(Store(tmp_path / "drill.db"), Settings())
    for recording in (False, True):
        page.recorder = recorder = Recorder(recording)
        page.show()
        page.hide()
        assert recorder.closed is not recording
    page.recorder = None
    page.store.close()


def test_settings_survive_wrong_types_and_a_corrupt_file(app, tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.settings import Settings

    (tmp_path / "settings.json").write_text(json.dumps({"cameras": None, "pass_mark": 90, "record_fps": "fast", "instructor": "Ustad"}))
    s = Settings.load()
    assert s.instructor == "Ustad" and s.pass_mark == 90.0 and s.record_fps == 30
    assert set(s.cameras) <= {"front", "side"}
    (tmp_path / "settings.json").write_text("{ not json")
    assert Settings.load().pass_mark == 80.0
    assert (tmp_path / "settings.bad").read_text() == "{ not json"


def test_history_shows_a_position_this_version_does_not_know(app, tmp_path):
    from desktop.pages.history import _title

    assert _title("savdhan") != "savdhan" and _title("from_the_future") == "from_the_future"


def test_start_stays_disabled_until_the_old_live_worker_has_released_the_cameras(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from PySide6.QtCore import QThread, Signal

    from backend.store.db import Store
    from desktop.pages import evaluate as page_module
    from desktop.settings import Settings
    import threading

    release = threading.Event()

    class SlowLive(QThread):
        frames = Signal(object)
        result = Signal(object)
        status = Signal(str)
        failed = Signal(str)

        def __init__(self, *args, **kwargs):
            super().__init__()

        def run(self):
            release.wait(10)

        def stop(self):
            pass

    monkeypatch.setattr(page_module, "LiveWorker", SlowLive)
    page = page_module.EvaluatePage(Store(tmp_path / "drill.db"), Settings())
    page._toggle_live()
    old = page.live
    page._toggle_live()  # stop
    assert not page.run_btn.isEnabled() and page.live is None
    page._toggle_live()  # an early restart is ignored
    assert page.live is None
    release.set()
    old.wait(5000)
    app.processEvents()
    assert page.run_btn.isEnabled() and page.run_btn.text() == "Start live"
    page.store.close()


def test_starting_without_cameras_offers_the_cameras_page(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.main_window import MainWindow
    from desktop.pages import evaluate as page_module
    from desktop.settings import Settings

    window = MainWindow(settings=Settings(cameras={"front": "", "side": ""}))
    window.show_page_named("evaluate")
    monkeypatch.setattr(page_module.QMessageBox, "question", lambda *a: page_module.QMessageBox.StandardButton.Yes)
    window.evaluate.run_btn.click()
    assert window.evaluate.live is None and window.pages.currentWidget() is window.cameras
    window.close()


def test_a_take_is_one_click_to_start_and_one_to_stop(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    import time

    import cv2
    import numpy as np

    from backend.store.db import Store
    from desktop.pages import record as page_module
    from desktop.settings import Settings

    for role in ("front", "side"):  # video files stand in for the two cameras
        out = cv2.VideoWriter(str(tmp_path / f"{role}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (320, 240))
        for i in range(30):
            out.write(np.full((240, 320, 3), i * 8, np.uint8))
        out.release()

    class NoPopUps:
        def __init__(self, *args, **kwargs):
            raise AssertionError("recording a take must not open a pop-up")

        question = information = warning = critical = __init__

    monkeypatch.setattr(page_module, "QMessageBox", NoPopUps)
    settings = Settings(cameras={r: str(tmp_path / f"{r}.mp4") for r in ("front", "side")}, recordings_dir=str(tmp_path / "rec"))
    page = page_module.RecordPage(Store(tmp_path / "drill.db"), settings)
    page.show()
    page.connect_btn.click()
    deadline = time.time() + 20
    while not page.record_btn.isEnabled() and time.time() < deadline:
        app.processEvents()
    page.labels.code.setText("P001")
    page.labels.fields["label"].setCurrentIndex(2)
    page.labels.actions["heels_together"].setChecked(True)
    for take in (1, 2):
        page.record_btn.click()
        assert page.recorder.recording
        time.sleep(0.6)
        page.record_btn.click()
        folder = tmp_path / "rec" / "Dataset" / "Savdhan" / f"take_{take}"
        assert not page.recorder.recording and (folder / "front.mp4").exists() and (folder / "side.mp4").exists()
        assert f"take_{take}" in page.status.text()
        import json
        meta = json.loads((folder / "take.json").read_text())
        assert meta["performer"] == "P001" and not meta["cadet"]
        assert meta["label"] == ("incorrect" if take == 1 else "unlabelled")
        assert meta["faults"] == (["heels_together"] if take == 1 else [])
    page.close_cameras()
    page.shutdown()
    page.store.close()


def test_missing_pdf_destination_is_an_error(app, tmp_path):
    from desktop.report import write_pdf
    with pytest.raises(OSError):
        write_pdf(tmp_path / "missing" / "report.pdf", "<p>Test</p>")


def test_a_report_carries_the_name_of_the_cadet_who_was_judged(app, tmp_path, monkeypatch):
    from backend.drill.evaluator import evaluate
    from backend.drill.rules import Position
    from backend.store.db import Store
    from desktop.pages import evaluate as page_module
    from desktop.settings import Settings
    from tests.test_drill_rules import front, hold, profile

    store = Store(":memory:")
    judged, other = store.add_cadet("Alpha"), store.add_cadet("Beta")
    page = page_module.EvaluatePage(store, Settings(coach_ai=False))
    page.refresh_cadets()
    page.cadet_box.setCurrentIndex(page.cadet_box.findData(judged))
    page._live_cadet = judged
    page._show_result(evaluate(hold(front(), profile()), Position.SAVDHAN)[0])
    page.cadet_box.setCurrentIndex(page.cadet_box.findData(other))
    written = []
    monkeypatch.setattr(page_module, "write_pdf", lambda _path, text: written.append(text))
    page.export_pdf_to(tmp_path / "report.pdf")
    assert "Alpha" in written[0] and "Beta" not in written[0]
    store.close()
