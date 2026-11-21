"""Main window: sidebar navigation and pages."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backend.store.db import Store
from desktop.pages.cadets import CadetsPage
from desktop.pages.calibration import CalibrationPage
from desktop.pages.evaluate import EvaluatePage
from desktop.pages.history import HistoryPage
from desktop.pages.settings_page import SettingsPage
from desktop.pages.squad import SquadPage
from desktop.settings import Settings, data_dir


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None, store: Store | None = None) -> None:
        super().__init__()
        self.settings = settings or Settings.load()
        self.store = store or Store(data_dir() / "drill.db")
        self.setWindowTitle("Drill Evaluation")
        self.resize(1400, 860)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 0, 12)
        side.setSpacing(2)
        app_title = QLabel("Drill Evaluation")
        app_title.setObjectName("AppTitle")
        subtitle = QLabel("Foot drill · Drill précis")
        subtitle.setObjectName("AppSubtitle")
        side.addWidget(app_title)
        side.addWidget(subtitle)

        self.pages = QStackedWidget()
        self.evaluate = EvaluatePage(self.store, self.settings)
        self.cadets = CadetsPage(self.store, self.settings.default_height_cm)
        self.squad = SquadPage(self.store, self.settings)
        self.history = HistoryPage(self.store)
        self.calibration = CalibrationPage(self.settings)
        self.settings_page = SettingsPage(self.settings)
        self.cadets.changed.connect(self.evaluate.refresh_cadets)
        self.cadets.changed.connect(self.history.refresh)

        self.nav = QButtonGroup(self)
        for i, (label, page) in enumerate(
            (
                ("Evaluate", self.evaluate),
                ("Squad", self.squad),
                ("Cadets", self.cadets),
                ("History", self.history),
                ("Calibration", self.calibration),
                ("Settings", self.settings_page),
            )
        ):
            self.pages.addWidget(page)
            btn = QPushButton(label)
            btn.setCheckable(True)
            self.nav.addButton(btn, i)
            side.addWidget(btn)
        side.addStretch(1)
        self.nav.idClicked.connect(self.show_page)
        self.nav.button(0).setChecked(True)

        layout.addWidget(sidebar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)
        self.evaluate.refresh_cadets()

    def show_page(self, index: int) -> None:
        self.nav.button(index).setChecked(True)
        self.pages.setCurrentIndex(index)
        if self.pages.currentWidget() is self.history:
            self.history.refresh()
        elif self.pages.currentWidget() is self.cadets:
            self.cadets.refresh()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.evaluate.shutdown()
        self.squad.shutdown()
        self.store.close()
        super().closeEvent(event)
