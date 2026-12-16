"""History page: past results, filterable by cadet, with rule details."""

from __future__ import annotations

from backend.i18n import t as tr
import csv
from datetime import datetime

from backend.drill import evaluator
from PySide6.QtCharts import QChart, QChartView, QDateTimeAxis, QLineSeries, QScatterSeries, QValueAxis
from PySide6.QtCore import QDateTime, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QPushButton,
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


def _title(position: str) -> str:
    try:
        return tr(POSITION_TITLES.get(Position(position), position))
    except ValueError:  # a position this version does not know: show it as stored
        return str(position)


class HistoryPage(QWidget):
    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('History'))
        title.setObjectName("PageTitle")
        root.addWidget(title)
        bar = QHBoxLayout()
        bar.addWidget(QLabel(tr('Cadet')))
        self.cadet_box = QComboBox()
        self.cadet_box.currentIndexChanged.connect(self._load)
        bar.addWidget(self.cadet_box)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary, 1)
        export = QPushButton(tr('Export CSV…'))
        export.clicked.connect(self._export_csv)
        bar.addWidget(export)
        root.addLayout(bar)
        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, 6)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels([tr('Date'), tr('Cadet'), tr('Position'), tr('Score'), tr('Result'), tr('Source')])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_detail)
        split.addWidget(self.table)
        self.detail = RuleTable()
        split.addWidget(self.detail)
        self.chart = QChartView()
        self.chart.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.chart.setMinimumHeight(200)
        split.addWidget(self.chart)
        root.addWidget(split, 1)
        self.refresh()

    def refresh(self) -> None:
        current = self.cadet_box.currentData()
        self.cadet_box.blockSignals(True)
        self.cadet_box.clear()
        self.cadet_box.addItem(tr('All cadets'), None)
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
                r["cadet_name"] or tr('(deleted)'),
                _title(r["position"]),
                "–" if r["score"] is None else f"{r['score']:.0f}",
                tr(r["verdict"]),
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
        self.summary.setText(tr('{0} evaluation(s), {1} passed', n, passes) if n else tr('No evaluations saved yet'))
        self.detail.setRowCount(0)
        self._update_chart()

    def _update_chart(self) -> None:
        """Scores over time for the selected cadet (or everyone), with the pass mark."""
        chart = QChart()
        chart.legend().hide()
        cadet = self.cadet_box.currentText() if self.cadet_box.currentData() is not None else tr('all cadets')
        chart.setTitle(tr('Scores over time: {0}', cadet))
        points = sorted(
            (datetime.fromisoformat(r["created_at"]), r["score"], r["passed"]) for r in self.rows if r["score"] is not None
        )
        line, good, bad, mark = QLineSeries(), QScatterSeries(), QScatterSeries(), QLineSeries()
        line.setColor(QColor("#4b5d2a"))
        for dots, colour in ((good, STATUS_COLOURS["pass"]), (bad, STATUS_COLOURS["fail"])):
            dots.setMarkerSize(10)
            dots.setColor(QColor(colour))
            dots.setBorderColor(QColor(colour))
        for when, score, passed in points:
            ms = QDateTime(when).toMSecsSinceEpoch()
            line.append(ms, score)
            (good if passed else bad).append(ms, score)
        x = QDateTimeAxis()
        if points:
            first = QDateTime(points[0][0]).toMSecsSinceEpoch()
            last = max(QDateTime(points[-1][0]).toMSecsSinceEpoch(), first + 60_000)
            pad = (last - first) * 0.05
            mark.append(first - pad, evaluator.PASS_MARK)
            mark.append(last + pad, evaluator.PASS_MARK)
            x.setRange(QDateTime.fromMSecsSinceEpoch(int(first - pad)), QDateTime.fromMSecsSinceEpoch(int(last + pad)))
            pen = QPen(Qt.GlobalColor.darkRed)
            pen.setStyle(Qt.PenStyle.DashLine)
            mark.setPen(pen)
        series_all = (mark, line, good, bad)
        for series in series_all:
            chart.addSeries(series)
        x.setFormat("dd MMM HH:mm")
        y = QValueAxis()
        y.setRange(0, 100)
        y.setTitleText(tr('Score (pass mark {0:.0f})', evaluator.PASS_MARK))
        chart.addAxis(x, Qt.AlignmentFlag.AlignBottom)
        chart.addAxis(y, Qt.AlignmentFlag.AlignLeft)
        for series in series_all:
            series.attachAxis(x)
            series.attachAxis(y)
        self.chart.setChart(chart)

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr('Export results'), "drill_results.csv", "CSV (*.csv)")
        if path:
            self.export_csv_to(path)

    def export_csv_to(self, path: str) -> None:
        rule_ids: list[str] = []
        for r in self.rows:
            for rule in r["rules"]:
                if rule["id"] not in rule_ids:
                    rule_ids.append(rule["id"])
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: opens cleanly in Excel
            writer = csv.writer(fh)
            writer.writerow(["date", "cadet", "position", "score", "verdict", "source", *rule_ids])
            for r in self.rows:
                by_id = {rule["id"]: rule for rule in r["rules"]}
                cells = []
                for rid in rule_ids:
                    rule = by_id.get(rid)
                    if rule is None:
                        cells.append("")
                    elif rule.get("value") is None:
                        cells.append(rule["status"])
                    else:
                        cells.append(f"{rule['status']} ({rule['value']:.0f} {rule.get('unit') or ''})".strip())
                score = "" if r["score"] is None else f"{r['score']:.0f}"
                writer.writerow([r["created_at"], r["cadet_name"] or "", r["position"], score, r["verdict"], r["source"] or "", *cells])
        self.summary.setText(tr('Exported {0} result(s) to {1}', len(self.rows), path))

    def _show_detail(self) -> None:
        sel = self.table.selectedItems()
        if sel:
            self.detail.set_rules(self.rows[sel[0].row()]["rules"])
