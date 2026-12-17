"""Hindi and Hinglish cover the whole app."""

import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", reason="Qt system libraries not available")

from backend import i18n  # noqa: E402
from backend.i18n_catalog import CATALOG  # noqa: E402


@pytest.fixture
def hindi():
    yield i18n.set_language
    i18n.set_language("English")


def test_translations_only_use_values_the_english_text_has():
    fields = lambda text: set(re.findall(r"(?<!\{)\{(\d+)(?::[^}]*)?\}", text))  # noqa: E731
    for english, (hi, hinglish) in CATALOG.items():
        for other in (hi, hinglish):
            assert other.strip(), english
            assert fields(other) <= fields(english), english
        assert re.search("[ऀ-ॿ]", hi) or hi == english or not re.search("[a-z]{4}", hi), english


def test_english_stays_the_default_and_unknown_text_passes_through(hindi):
    assert i18n.t("Dashboard") == "Dashboard"
    hindi("Hindi")
    assert i18n.t("Dashboard") == "डैशबोर्ड"
    assert i18n.t("Live: {0}", "front") == "लाइव: front"
    assert i18n.t("something new") == "something new"


# names, products, file paths and units that stay as they are in every language
KEEP = re.compile(
    r"Simulation Development Division|SDD|MCEME|MDAS|GPU|CUDA|cuDNN|PyTorch|ONNX|Runtime|Qt|PySide6|NVIDIA|GeForce|RTX|RTMPose|YOLO\S*|Ollama|Qwen|Llama|PDF|CSV|USB|rtsp\S*|http\S*|"
    r"start_ai_coach\.ps1|[A-Za-z]:\\\S+|\S+\.(json|mp4|zip|ps1|db|pt)|Ctrl\+\S+|Unit / regiment|Recruits|Rifle units|NCC \w+|Laptop|Core|Intel|AMD|Ryzen"
)


def _texts(window):
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QTableWidget, QTabWidget, QWidget

    yield window.windowTitle()
    for w in window.findChildren(QWidget):
        yield w.toolTip()
        if isinstance(w, (QLabel, QAbstractButton)):
            yield w.text()
        elif isinstance(w, QGroupBox):
            yield w.title()
        elif isinstance(w, QLineEdit):
            yield w.placeholderText()
        elif isinstance(w, QComboBox) and w.objectName() != "keep-english":
            yield from (w.itemText(i) for i in range(w.count()))
        elif isinstance(w, QTabWidget):
            yield from (w.tabText(i) for i in range(w.count()))
        elif isinstance(w, QTableWidget):
            yield from (w.horizontalHeaderItem(i).text() for i in range(w.columnCount()) if w.horizontalHeaderItem(i))


@pytest.mark.parametrize("language", ["Hindi", "Hinglish"])
def test_no_english_sentences_left_on_any_page(tmp_path, monkeypatch, hindi, language):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.settings import Settings

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    hindi(language)
    from desktop.main_window import MainWindow

    window = MainWindow(settings=Settings(coach_language=language))
    left = []
    for text in _texts(window):
        plain = KEEP.sub(" ", re.sub(r"(?i)simulation development division", " ", re.sub(r"<[^>]+>", " ", text or "")))
        if language == "Hindi":
            found = re.findall(r"\b[A-Za-z]{3,}(?: [A-Za-z]{2,})+\b", plain)
        else:  # Hinglish is in English letters: look for words that only English would use
            found = re.findall(r"\b(the|and|with|your|this|that|before|after|from|first|here|every|cannot|please)\b", plain, re.I)
        if found:
            left.append(text)
    window.close()
    app.processEvents()
    assert not left, sorted(set(left))


def test_language_is_asked_every_start_until_one_is_made_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop import language_dialog
    from desktop.settings import Settings

    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    shown = []

    def answer(language, remember):
        def run(dialog):
            shown.append(language)
            next(b for b in dialog.group.buttons() if b.property("language") == language).setChecked(True)
            dialog.remember.setChecked(remember)
            return QtWidgets.QDialog.DialogCode.Accepted

        monkeypatch.setattr(language_dialog.LanguageDialog, "exec", run)

    answer("Hindi", False)
    language_dialog.choose_language(Settings.load())
    assert Settings.load().coach_language == "Hindi" and Settings.load().ask_language
    answer("Hinglish", True)
    language_dialog.choose_language(Settings.load())
    assert Settings.load().coach_language == "Hinglish" and not Settings.load().ask_language
    language_dialog.choose_language(Settings.load())
    assert shown == ["Hindi", "Hinglish"], "not asked once a default is set"


# runs the real start-up (python -m desktop) off screen, answering the language question
STARTUP = """
import runpy, sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from desktop import language_dialog

def answer(dialog):
    next(b for b in dialog.group.buttons() if b.property("language") == "Hindi").setChecked(True)
    return QDialog.DialogCode.Accepted

language_dialog.LanguageDialog.exec = answer
# Exercise the splash, real window and translation without compiling TensorRT engines.
from desktop import workers
from unittest.mock import Mock
workers.get_estimator = lambda settings: fake
fake = Mock()
fake.name = "test"

def run(*args):
    def check():
        from backend.i18n import set_language
        wanted = {"English": "&Yes", "Hindi": "\\u0939\\u093e\\u0901", "Hinglish": "Haan"}
        ok = True
        for language, yes in wanted.items():
            set_language(language)
            S = QMessageBox.StandardButton
            box = QMessageBox(QMessageBox.Icon.Question, "t", "q", S.Yes | S.No | S.Save | S.Discard | S.Cancel | S.Ok | S.Close)
            texts = [b.text() for b in box.buttons()]
            shown = box.button(S.Yes).text()
            ok = ok and all(t.strip() for t in texts) and (shown == yes or (language == "Hinglish" and "aa" in shown.lower()))
            print(language, ascii(texts))
        from backend.coach.local_model import stop_started_server
        stop_started_server()  # a server this run started would keep the output pipe open
        print("STARTED", ok, flush=True)
        QApplication.closeAllWindows()
        QApplication.quit()
    def ready():
        from desktop.main_window import MainWindow
        if any(isinstance(w, MainWindow) and w.isVisible() for w in QApplication.topLevelWidgets()):
            check()
        else:
            QTimer.singleShot(100, ready)
    QTimer.singleShot(100, ready)
    return real()

real = QApplication.exec
QApplication.exec = run
runpy.run_module("desktop", run_name="__main__")
"""


def test_the_app_starts_and_translates_dialog_buttons(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "DRILLEVAL_HOME": str(tmp_path), "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(root)}
    done = subprocess.run([sys.executable, "-c", STARTUP], cwd=root, env=env, capture_output=True, timeout=120)
    out = done.stdout.decode(errors="replace")
    assert done.returncode == 0 and "STARTED True" in out, out + done.stderr.decode(errors="replace")[-3000:]


def test_saving_a_new_language_switches_the_app_at_once(tmp_path, monkeypatch, hindi):
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop.main_window import MainWindow
    from desktop.settings import Settings

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.drill_windows = []
    hindi("English")
    first = MainWindow(settings=Settings())
    first.show()
    first.show_page_named("settings")
    for language, title in (("Hindi", "डैशबोर्ड"), ("English", "Dashboard")):
        window = app.drill_windows[-1] if app.drill_windows else first
        page = window.settings_page
        page.coach_language.setCurrentIndex(page.coach_language.findData(language))
        page._save()
        app.processEvents()
        new = app.drill_windows[-1]
        assert new is not window and new.isVisible() and not window.isVisible()
        assert new.nav.button(0).text() == title
        assert new.pages.currentWidget() is new.settings_page
        assert new.store.cadets() == [], "the database stays open"
    app.drill_windows[-1].close()
    app.processEvents()
