import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_settings_page_saves_and_applies(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from backend.drill import evaluator
    from desktop.pages.settings_page import SettingsPage
    from desktop.settings import Settings

    settings = Settings()
    page = SettingsPage(settings)
    assert not page.dirty and not page.save_btn.isEnabled()
    page.pass_mark.setValue(75)
    page.rtm_mode.setCurrentIndex(page.rtm_mode.findData("performance"))
    page.rec_fps.setValue(25)
    page.require_photos.setChecked(True)
    assert page.dirty
    page._save()
    assert not page.dirty
    assert evaluator.PASS_MARK == 75
    loaded = Settings.load()
    assert loaded.pass_mark == 75 and loaded.rtm_mode == "performance" and loaded.record_fps == 25 and loaded.require_all_photos
    assert loaded.estimator_kwargs()["mode"] == "performance"
    page.pass_mark.setValue(90)
    page._load_values()  # undo
    assert page.pass_mark.value() == 75 and not page.dirty
    Settings().apply()  # restore the default pass mark for other tests
    assert evaluator.PASS_MARK == 80
