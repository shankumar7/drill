"""History page: past results, filterable by cadet, with rule details."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.drill.rules import POSITION_TITLES, Position
from backend.store.db import Store
from desktop.theme import STATUS_COLOURS, VERDICT_COLOURS
from desktop.widgets import RuleTable


class HistoryPage(QWidget):
    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel("History")
        title.setObjectName("PageTitle")
        root.addWidget(title)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Cadet"))
        self.cadet_box = QComboBox()
        self.cadet_box.currentIndexChanged.connect(self._load)
        bar.addWidget(self.cadet_box)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary, 1)
        root.addLayout(bar)
        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Date", "Cadet", "Position", "Score", "Result", "Source"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_detail)
        split.addWidget(self.table)
        self.detail = RuleTable()
        split.addWidget(self.detail)
        root.addWidget(split, 1)
        self.refresh()

    def refresh(self) -> None:
        current = self.cadet_box.currentData()
        self.cadet_box.blockSignals(True)
        self.cadet_box.clear()
        self.cadet_box.addItem("All cadets", None)
        for c in self.store.cadets():
            self.cadet_box.addItem(c.name, c.id)
        self.cadet_box.setCurrentIndex(max(self.cadet_box.findData(current), 0))
        self.cadet_box.blockSignals(False)
        self._load()

    def _load(self) -> None:
        self.rows = self.store.results(self.cadet_box.currentData())
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            passed = r["passed"]
            cells = [
                r["created_at"].replace("T", " "),
                r["cadet_name"] or "(deleted)",
                POSITION_TITLES.get(Position(r["position"]), r["position"]),
                "–" if r["score"] is None else f"{r['score']:.0f}",
                r["verdict"],
                r["source"] or "",
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 4:
                    item.setForeground(QColor(VERDICT_COLOURS.get(r["verdict"], STATUS_COLOURS["fail"])))
                self.table.setItem(i, col, item)
        self.table.resizeColumnsToContents()
        n = len(self.rows)
        passes = sum(r["passed"] for r in self.rows)
        self.summary.setText(f"{n} evaluation(s), {passes} passed" if n else "No evaluations saved yet")
        self.detail.setRowCount(0)

    def _show_detail(self) -> None:
        sel = self.table.selectedItems()
        if sel:
            self.detail.set_rules(self.rows[sel[0].row()]["rules"])
