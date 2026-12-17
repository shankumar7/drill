"""Main window: sidebar navigation and pages."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backend.drill.rules import ONCE
from backend.i18n import language, set_language, t as tr
from backend.store.db import Store
from desktop.icons import nav_icon
from desktop.speaker import CommandSpeaker
from desktop.voice import VoiceListener
from desktop.threads import retire, wait_all
from desktop.pages.cadets import CadetsPage
from desktop.pages.calibration import CalibrationPage
from desktop.pages.cameras import CamerasPage
from desktop.pages.dashboard import LOGO, ORG_NAME, SDD_LOGO, DashboardPage, gpu_name
from desktop.pages.evaluate import EvaluatePage
from desktop.pages.history import HistoryPage
from desktop.pages.record import RecordPage
from desktop.pages.settings_page import SettingsPage
from desktop.settings import Settings, data_dir
from desktop.workers import ModelWarmup

# name, sidebar label (with icon), keyboard shortcut
PAGES = (
    ("dashboard", "Dashboard", "Ctrl+1"),
    ("evaluate", "Evaluate", "Ctrl+2"),
    ("cadets", "Cadets", "Ctrl+3"),
    ("history", "History", "Ctrl+4"),
    ("cameras", "Cameras", "Ctrl+5"),
    ("record", "Record footage", "Ctrl+6"),
    ("calibration", "Calibration", "Ctrl+7"),
    ("settings", "Settings", "Ctrl+8"),
)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None, store: Store | None = None, startup=None) -> None:
        super().__init__()
        self._replaced = False  # set once a window in another language has taken over
        self.settings = settings or Settings.load()
        self.store = store or Store(data_dir() / "drill.db")
        self.setWindowTitle(tr('SDD-MDAS — Military Drill Evaluation · ') + ORG_NAME)
        self.resize(1440, 880)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(224)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 16, 0, 12)
        side.setSpacing(2)
        logos = QHBoxLayout()
        logos.setSpacing(10)
        logos.addStretch(1)
        for path, size, tip in ((SDD_LOGO, 72, ORG_NAME), (LOGO, 80, tr('Military Drill Analysis System'))):
            if Path(path).exists():
                logo = QLabel()
                logo.setToolTip(tip)
                logo.setPixmap(QPixmap(str(path)).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
                logos.addWidget(logo)
        logos.addStretch(1)
        side.addLayout(logos)
        app_title = QLabel(tr("Drill Evaluation"))
        app_title.setObjectName("AppTitle")
        app_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel("SDD · MCEME")
        subtitle.setObjectName("AppSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(app_title)
        side.addWidget(subtitle)

        self.pages = QStackedWidget()
        self.dashboard = DashboardPage(self.store, self.settings)
        self.evaluate = EvaluatePage(self.store, self.settings)
        self.cadets = CadetsPage(self.store, self.settings.default_height_cm, self.settings)
        self.history = HistoryPage(self.store)
        self.cameras = CamerasPage(self.settings)
        self.record = RecordPage(self.store, self.settings)
        self.calibration = CalibrationPage(self.settings)
        self.settings_page = SettingsPage(self.settings)
        self.page_widgets = {
            "dashboard": self.dashboard, "evaluate": self.evaluate, "cadets": self.cadets,
            "history": self.history, "cameras": self.cameras, "record": self.record, "calibration": self.calibration, "settings": self.settings_page,
        }  # fmt: skip
        self.page_names = [name for name, _, _ in PAGES]

        self.cadets.changed.connect(self.evaluate.refresh_cadets)
        self.cadets.changed.connect(self.history.refresh)
        self.cadets.changed.connect(self.record.refresh_cadets)
        self.evaluate.saved.connect(self.history.refresh)
        self.dashboard.navigate.connect(self.show_page_named)
        self.cameras.saved.connect(self._update_footer)
        self.settings_page.saved.connect(self._update_footer)
        self.settings_page.saved.connect(self._settings_saved)

        self.nav = QButtonGroup(self)
        for i, (name, label, shortcut) in enumerate(PAGES):
            self.pages.addWidget(self.page_widgets[name])
            btn = QPushButton(tr(label))
            btn.setIcon(nav_icon(name))
            btn.setIconSize(QSize(22, 22))
            btn.setCheckable(True)
            btn.setToolTip(f"{tr(label)}  ({shortcut})")
            self.nav.addButton(btn, i)
            side.addWidget(btn)
            QShortcut(QKeySequence(shortcut), self, activated=lambda i=i: self.show_page(i))
        side.addStretch(1)
        self.mic_btn = QPushButton(tr('Voice commands: off'))
        self.mic_btn.setCheckable(True)
        self.mic_btn.setIcon(nav_icon("mic"))
        self.mic_btn.setIconSize(QSize(22, 22))
        self.mic_btn.setToolTip(tr("Listen for the instructor's drill commands (Savdhan, Vishram, Aaram se, Salute, Tej chaal, Dheere chaal, Tham)"))
        side.addWidget(self.mic_btn)
        self.enroll_btn = QPushButton(tr('Enrol instructor voice'))
        self.enroll_btn.setToolTip(tr('Say 5 drill commands so only your voice is obeyed'))
        self.enroll_btn.clicked.connect(self._enroll_voice)
        side.addWidget(self.enroll_btn)
        self.lock_box = QCheckBox(tr('Obey only enrolled voice'))
        self.lock_box.setChecked(self.settings.voice_lock)
        self.lock_box.setStyleSheet("color: #e6dcc3; padding: 2px 18px;")
        self.lock_box.toggled.connect(self._lock_toggled)
        side.addWidget(self.lock_box)
        self.voice_text = QLabel("")
        self.voice_text.setObjectName("SidebarFooter")
        self.voice_text.setWordWrap(True)
        side.addWidget(self.voice_text)
        self.voice = VoiceListener(self.settings, self)
        self.voice.status.connect(lambda t: self.voice_text.setText(t))
        self.voice.heard.connect(lambda t: self.voice_text.setText(tr('Heard: {0}', t)))
        self.voice.command.connect(self._voice_command)
        self.voice.enroll_progress.connect(self._enroll_progress)
        self.voice.enrolled.connect(self._enroll_done)
        self.mic_btn.toggled.connect(self._toggle_voice)
        self.speaker = CommandSpeaker(self)
        self.speaker.speaking.connect(self.voice.set_speaking)
        self.evaluate.call_command.connect(self._call_command)
        self.evaluate.open_cameras.connect(lambda: self.show_page_named("cameras"))
        self.footer = QLabel("")
        self.footer.setObjectName("SidebarFooter")
        self.footer.setWordWrap(True)
        side.addWidget(self.footer)
        self.nav.idClicked.connect(self.show_page)

        layout.addWidget(sidebar)
        body = QVBoxLayout()
        body.addWidget(self.pages, 1)
        layout.addLayout(body, 1)
        if startup is not None and not (data_dir() / "setup.done").exists():
            guide = QPushButton()
            guide.setMinimumHeight(48)
            body.insertWidget(0, guide)
            steps = iter([("cameras", "1. Connect cameras"), ("calibration", "2. Mark the floor"),
                          ("evaluate", "3. Try a live evaluation"), (None, "Finish setup")])

            def advance():
                page, label = next(steps)
                guide.setText(tr(label))
                guide.clicked.disconnect()
                if page:
                    def visit():
                        self.show_page_named(page)
                        advance()
                    guide.clicked.connect(visit)
                else:
                    def finish():
                        (data_dir() / "setup.done").touch()
                        guide.hide()
                    guide.clicked.connect(finish)
            guide.clicked.connect(advance)
            advance()
        self.setCentralWidget(central)
        self.evaluate.refresh_cadets()
        self.model_status = tr('Pose model: loading…')
        self._update_footer()
        self.show_page(0)

        # load the pose model in the background so the first evaluation is instant
        self.warmup = ModelWarmup(self.settings)
        if startup is not None:  # the splash already loaded the services
            if startup.pose_name:
                self.model_status = tr('Pose model ready ({0})', startup.pose_name.split(':')[0])
            else:
                self.model_status = tr('Pose model: will load on first evaluation')
            if startup.warnings:
                self.model_status += "\n⚠ " + "\n⚠ ".join(startup.warnings)
            self._update_footer()
            for w in startup.warnings:
                self.statusBar().showMessage("⚠ " + w, 15000)
        else:
            self.warmup.ready.connect(lambda name: self._set_model_status(tr('Pose model ready ({0})', name.split(':')[0])))
            self.warmup.failed.connect(lambda _msg: self._set_model_status(tr('Pose model: will load on first evaluation')))
            self.warmup.start()

    def _toggle_voice(self, on: bool) -> None:
        self.mic_btn.setText(tr('Voice commands: on') if on else tr('Voice commands: off'))
        if on:
            self.voice.start()
            if not self.voice.active:  # no microphone
                self.mic_btn.blockSignals(True)
                self.mic_btn.setChecked(False)
                self.mic_btn.setText(tr('Voice commands: off'))
                self.mic_btn.blockSignals(False)
        else:
            self.voice.stop()

    def _enroll_voice(self) -> None:
        if not self.mic_btn.isChecked():
            self.mic_btn.setChecked(True)
        if not self.voice.active:
            return
        self.voice_text.setText(tr('Enrolling: loading models…'))
        self.voice.enroll()

    def _enroll_progress(self, done: int, needed: int) -> None:
        self.voice_text.setText(tr('Enrolling instructor voice: say a command ({0}/{1})', done, needed))

    def _enroll_done(self) -> None:
        self.voice_text.setText(tr('Instructor voice enrolled'))
        self.enroll_btn.setText(tr('Re-enrol instructor voice'))

    def _lock_toggled(self, on: bool) -> None:
        self.settings.voice_lock = on
        try:
            self.settings.save()
        except OSError:
            pass

    def _call_command(self, position) -> None:
        done = lambda: self.evaluate.command_called(position)  # noqa: E731
        if position in ONCE and self.evaluate.live is not None:
            # watch for the movement before the word is given, or its start is missed
            self.evaluate.command_called(position)
            done = None
        if not self.speaker.say(position, done):
            QMessageBox.information(
                self, tr('No Hindi voice'),
                tr('Windows has no Hindi voice yet. Open Settings → Time & language → Speech → Add voices, add Hindi, then press the button again.'),
            )  # fmt: skip

    def _voice_command(self, cmd) -> None:
        self.show_page_named("evaluate")
        msg = self.evaluate.apply_voice_command(cmd.position, cmd.halt)
        self.voice_text.setText(f"🎤 {msg}")
        self.statusBar().showMessage(tr('Voice command: {0}', msg), 8000)

    def _settings_saved(self) -> None:
        if self.settings.coach_language != language():
            QTimer.singleShot(0, self._change_language)  # after the Save button has finished
        self.history.refresh()
        self.record.resolution.setCurrentText(self.settings.record_resolution)
        self.record.fps.setValue(int(self.settings.record_fps))
        if not self.warmup.isRunning():  # load the (possibly changed) pose model in the background
            retire(self.warmup)
            self._set_model_status(tr('Pose model: loading…'))
            self.warmup = ModelWarmup(self.settings)
            self.warmup.ready.connect(lambda name: self._set_model_status(tr('Pose model ready ({0})', name.split(':')[0])))
            self.warmup.failed.connect(lambda _msg: self._set_model_status(tr('Pose model: will load on first evaluation')))
            self.warmup.start()

    def _change_language(self) -> None:
        """Every label is written when a window is built, so build a new one in the chosen language."""
        if self._replaced or self.settings.coach_language == language():
            return
        busy = (
            self.evaluate.live is not None
            or self.evaluate.result is not None
            or self.record.recorder is not None
        )
        if busy and QMessageBox.question(
            self, tr('Change language now?'),
            tr('Running cameras will stop and the evaluation on screen will be cleared. No keeps it until you restart the app.'),
        ) != QMessageBox.StandardButton.Yes:
            self.settings_page.status.setText(tr(' Restart the app to change the language.').strip())
            return
        listening = self.mic_btn.isChecked()
        page = self.page_names[self.pages.currentIndex()]
        self._release()  # microphone and cameras, before the new window wants them
        set_language(self.settings.coach_language)
        window = MainWindow(settings=self.settings, store=self.store)
        window.show_page_named(page)
        window.settings_page.status.setText(tr('✓ Saved {0:%H:%M}.{1}', datetime.now(), ""))
        window.setGeometry(self.geometry())
        window.setWindowState(self.windowState())
        app = QApplication.instance()
        # both are kept: destroying a window whose threads are still ending would abort Qt
        app.drill_windows = [*getattr(app, "drill_windows", []), self, window]
        self._replaced = True
        window.show()
        self.close()
        if listening:
            window.mic_btn.setChecked(True)

    def _set_model_status(self, text: str) -> None:
        self.model_status = text
        self._update_footer()

    def _update_footer(self) -> None:
        gpu = gpu_name()
        cams = sum(1 for d in self.settings.cameras.values() if d.strip())
        self.footer.setText(
            tr('{0}\n{1} camera(s) assigned\n{2}', '● GPU: ' + gpu if gpu else tr('● CPU mode'), cams, self.model_status)
        )

    def show_page_named(self, name: str) -> None:
        self.show_page(self.page_names.index(name))

    def show_page(self, index: int) -> None:
        if self.pages.currentWidget() is self.settings_page and self.settings_page.dirty and self.pages.widget(index) is not self.settings_page:
            from PySide6.QtWidgets import QMessageBox

            answer = QMessageBox.question(
                self, tr('Unsaved settings'), tr('Save your changes to the settings?'),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            )  # fmt: skip
            if answer == QMessageBox.StandardButton.Cancel:
                self.nav.button(self.pages.currentIndex()).setChecked(True)
                return
            if answer == QMessageBox.StandardButton.Save:
                self.settings_page._save()
            else:
                self.settings_page._load_values()
        self.nav.button(index).setChecked(True)
        self.pages.setCurrentIndex(index)
        page = self.pages.currentWidget()
        if page is self.history:
            self.history.refresh()
        elif page is self.cadets:
            self.cadets.refresh()
        elif page is self.dashboard:
            self.dashboard.refresh()

    def _release(self) -> None:
        self.voice.stop()
        retire(self.warmup)
        self.evaluate.shutdown()
        self.cameras.shutdown()
        self.record.shutdown()
        wait_all()

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._replaced:  # otherwise the new window carries on with the database and AI coach
            self._release()
            from backend.coach.local_model import stop_started_server

            stop_started_server()  # free the GPU memory the AI coach holds
            self.store.close()
        super().closeEvent(event)
