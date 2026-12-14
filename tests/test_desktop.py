"""Desktop app smoke test (runs off-screen)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", reason="Qt system libraries not available")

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
    window.evaluate.take_dir = tmp_path / "Savdhan" / "take_1"
    [result] = evaluate(hold(front(), profile()), Position.SAVDHAN)
    window.evaluate._show_result(result, n_holds=1)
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


def test_voice_command_switches_drill(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.main_window import MainWindow
    from desktop.settings import Settings

    window = MainWindow(settings=Settings(coach_ai=False))
    window._voice_command(__import__("backend.voice", fromlist=["match_command"]).match_command("Vishram"))
    assert window.pages.currentWidget() is window.evaluate
    assert window.evaluate._position().value == "vishram"
    window._voice_command(__import__("backend.voice", fromlist=["match_command"]).match_command("Tham"))
