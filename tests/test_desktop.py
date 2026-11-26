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
