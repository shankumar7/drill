"""Dashboard: overview of cadets, results, system and cameras, with quick actions."""

from __future__ import annotations

from backend.i18n import t as tr
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.drill.rules import POSITION_TITLES, Position
from backend.store.db import Store
from desktop.settings import Settings, data_dir
from desktop.theme import MUTED, OLIVE, STATUS_COLOURS, VERDICT_COLOURS

LOGO = Path(__file__).resolve().parent.parent / "assets" / "logo.png"
SDD_LOGO = Path(__file__).resolve().parent.parent / "assets" / "sdd_logo.png"
ORG_NAME = "Simulation Development Division (SDD), MCEME"


def gpu_name() -> str | None:
    try:
        import torch

        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:  # pragma: no cover
        return None


class StatCard(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        self.value = QLabel("–")
        self.value.setStyleSheet(f"font-size: 26pt; font-weight: 700; color: {OLIVE};")
        caption = QLabel(title)
        caption.setStyleSheet(f"color: {MUTED}; font-size: 9.5pt;")
        self.sub = QLabel("")
        self.sub.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        layout.addWidget(self.value)
        layout.addWidget(caption)
        layout.addWidget(self.sub)

    def set(self, value: str, sub: str = "") -> None:
        self.value.setText(value)
        self.sub.setText(sub)


class DashboardPage(QWidget):
    navigate = Signal(str)  # page name

    def __init__(self, store: Store, settings: Settings) -> None:
        super().__init__()
        self.store = store
        self.settings = settings
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        hero = QFrame()
        hero.setObjectName("Hero")
        h = QHBoxLayout(hero)
        h.setContentsMargins(20, 16, 20, 16)
        logo = QLabel()
        if LOGO.exists():
            logo.setPixmap(QPixmap(str(LOGO)).scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        h.addWidget(logo)
        text = QVBoxLayout()
        org = QLabel(ORG_NAME.upper())
        org.setStyleSheet("color: #e8e1cf; font-size: 9pt; font-weight: 700; letter-spacing: 2px;")
        text.addWidget(org)
        title = QLabel(tr('Military Drill Evaluation'))
        title.setStyleSheet("color: white; font-size: 20pt; font-weight: 700;")
        sub = QLabel(tr('Automatic, précis-based assessment of foot drill for individual cadets, with a front and a side camera'))
        sub.setStyleSheet("color: #e8e1cf; font-size: 10.5pt;")
        self.greeting = QLabel("")
        self.greeting.setStyleSheet("color: #cfd6bf; font-size: 9.5pt;")
        text.addWidget(title)
        text.addWidget(sub)
        text.addWidget(self.greeting)
        h.addLayout(text, 1)
        if SDD_LOGO.exists():
            sdd = QLabel()
            sdd.setToolTip(ORG_NAME)
            sdd.setPixmap(QPixmap(str(SDD_LOGO)).scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            h.addWidget(sdd)
        actions = QVBoxLayout()
        for label, page, primary in ((tr('Evaluate a cadet'), "evaluate", True), (tr('Set up cameras'), "cameras", False)):
            b = QPushButton(tr(label))
            b.setObjectName("HeroPrimary" if primary else "HeroButton")
            b.clicked.connect(lambda _=False, p=page: self.navigate.emit(p))
            actions.addWidget(b)
        h.addLayout(actions)
        root.addWidget(hero)

        stats = QGridLayout()
        stats.setSpacing(12)
        self.cards = {
            "cadets": StatCard(tr('Cadets on the roster')),
            "evaluations": StatCard(tr('Evaluations saved')),
            "pass_rate": StatCard(tr('Pass rate')),
            "week": StatCard(tr('Evaluations in the last 7 days')),
        }
        for i, card in enumerate(self.cards.values()):
            stats.addWidget(card, 0, i)
        root.addLayout(stats)

        lower = QHBoxLayout()
        lower.setSpacing(12)
        recent_card = QFrame()
        recent_card.setObjectName("Card")
        rc = QVBoxLayout(recent_card)
        rc.addWidget(self._section(tr('Recent evaluations')))
        self.recent = QTableWidget(0, 5)
        self.recent.setAlternatingRowColors(True)
        self.recent.setHorizontalHeaderLabels([tr('When'), tr('Cadet'), tr('Position'), tr('Score'), tr('Result')])
        self.recent.verticalHeader().setVisible(False)
        self.recent.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.recent.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.recent.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.recent.horizontalHeader().setStretchLastSection(True)
        self.recent.setStyleSheet("QTableWidget { border: none; }")
        rc.addWidget(self.recent)
        lower.addWidget(recent_card, 3)

        system_card = QFrame()
        system_card.setObjectName("Card")
        sc = QVBoxLayout(system_card)
        sc.addWidget(self._section(tr('System')))
        self.system = QLabel("")
        self.system.setWordWrap(True)
        self.system.setTextFormat(Qt.TextFormat.RichText)
        sc.addWidget(self.system)
        sc.addStretch(1)
        lower.addWidget(system_card, 2)
        root.addLayout(lower, 1)
        self.refresh()

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-size: 12pt; font-weight: 600;")
        return label

    def refresh(self) -> None:
        results = self.store.results()
        cadets = self.store.cadets()
        n = len(results)
        passed = sum(r["passed"] for r in results)
        week_ago = datetime.now() - timedelta(days=7)
        week = sum(1 for r in results if datetime.fromisoformat(r["created_at"]) >= week_ago)
        self.cards["cadets"].set(str(len(cadets)), tr('{0} unit(s)', len({c.unit for c in cadets if c.unit})) if cadets else tr('add them on the Cadets page'))
        self.cards["evaluations"].set(str(n), tr('{0} cadet(s) evaluated', len({r['cadet_id'] for r in results if r['cadet_id']})))
        self.cards["pass_rate"].set(f"{100 * passed / n:.0f}%" if n else "–", tr('{0} of {1} passed', passed, n) if n else tr('no results yet'))
        self.cards["week"].set(str(week), "")
        hour = datetime.now().hour
        part = tr("morning" if hour < 12 else "afternoon" if hour < 17 else "evening")
        who = f", {self.settings.instructor}" if self.settings.instructor else ""
        self.greeting.setText(tr('Good {0}{1}.', part, who) + (tr('  Unit: {0}', self.settings.unit) if self.settings.unit else ""))

        self.recent.setRowCount(min(n, 8))
        for i, r in enumerate(results[:8]):
            verdict = r["verdict"]
            cells = [
                r["created_at"].replace("T", " ")[:16],
                r["cadet_name"] or tr('(deleted)'),
                tr(POSITION_TITLES.get(Position(r["position"]), r["position"])),
                "–" if r["score"] is None else f"{r['score']:.0f}",
                tr(verdict),
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 4:
                    item.setForeground(QColor(VERDICT_COLOURS.get(verdict, STATUS_COLOURS["fail"])))
                self.recent.setItem(i, col, item)

        gpu = gpu_name()
        assigned = [f"{role} ({dev})" for role, dev in self.settings.cameras.items() if dev.strip()]
        calibrated = sorted(p.stem for p in (data_dir() / "calibration").glob("*.yaml"))
        model = {"auto": tr('automatic (RTMPose with feet, else YOLO11)'), "rtmpose": tr('RTMPose with feet'), "yolo": "YOLO11"}.get(
            self.settings.pose_model, self.settings.pose_model
        )
        ok, warn = "#2e7d32", "#b7791f"
        lines = [
            f"<b>{tr('Processor')}:</b> <span style='color:{(ok if gpu else warn)}'>{gpu or tr('CPU only (slower; standing positions)')}</span>",
            tr('<b>Pose model:</b> {0}', model),
            f"<b>{tr('Cameras assigned')}:</b> <span style='color:{(ok if assigned else warn)}'>{', '.join(assigned) or tr('none (Cameras page)')}</span>",
            f"<b>{tr('Floor-calibrated')}:</b> <span style='color:{(ok if calibrated else warn)}'>{', '.join(calibrated) or tr('none (needed for height measurement)')}</span>",
            tr('<b>Quick-march standard:</b> {0:g} paces/min', self.settings.paces_per_min),
            f"<b>{tr('Data folder')}:</b> <span style='color:{MUTED}'>{data_dir()}</span>",
        ]
        self.system.setText("<br/><br/>".join(lines))
