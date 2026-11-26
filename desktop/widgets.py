"""Reusable widgets: camera tile, score badge, rule table."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from desktop.theme import BORDER, MUTED, STATUS_COLOURS, STATUS_LABELS, VERDICT_COLOURS


def to_pixmap(image_bgr: np.ndarray) -> QPixmap:
    rgb = np.ascontiguousarray(image_bgr[:, :, ::-1])
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy())


class CameraTile(QLabel):
    """Shows one camera's frame, scaled to fit, keeping its aspect ratio."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        self._pixmap: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(160, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet(f"background: #20261b; border-radius: 8px; color: {MUTED};")
        self.clear_frame()

    def clear_frame(self, text: str | None = None) -> None:
        self._pixmap = None
        self.setPixmap(QPixmap())
        self.setText(text or f"{self.title.capitalize()} camera\nno video")

    def show_frame(self, image_bgr: np.ndarray) -> None:
        self._pixmap = to_pixmap(image_bgr)
        self._rescale()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap is not None:
            self.setPixmap(
                self._pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )


class ScoreBadge(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        self.position = QLabel("No evaluation yet")
        self.position.setStyleSheet("font-size: 12pt; font-weight: 600;")
        self.score = QLabel("–")
        self.score.setStyleSheet("font-size: 34pt; font-weight: 700;")
        self.verdict = QLabel("")
        self.verdict.setStyleSheet("font-size: 11pt; font-weight: 700;")
        self.detail = QLabel("")
        self.detail.setObjectName("Muted")
        self.detail.setWordWrap(True)
        for w in (self.position, self.score, self.verdict, self.detail):
            layout.addWidget(w)

    def set_result(self, title: str, score: float | None, verdict: str, detail: str) -> None:
        self.position.setText(title)
        self.score.setText("–" if score is None else f"{score:.0f}")
        colour = VERDICT_COLOURS.get(verdict, STATUS_COLOURS["fail"])
        self.verdict.setText(verdict)
        self.verdict.setStyleSheet(f"font-size: 11pt; font-weight: 700; color: {colour};")
        self.score.setStyleSheet(f"font-size: 34pt; font-weight: 700; color: {colour};")
        self.detail.setText(detail)

    def clear(self, text: str = "No evaluation yet") -> None:
        self.position.setText(text)
        self.score.setText("–")
        self.score.setStyleSheet("font-size: 34pt; font-weight: 700;")
        self.verdict.setText("")
        self.detail.setText("")


class RuleTable(QTableWidget):
    HEADERS = ("Result", "Check", "Measured", "Target", "Camera", "Précis")

    def __init__(self) -> None:
        super().__init__(0, len(self.HEADERS))
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        # re-measure row heights whenever a column changes width, so wrapped text is never cut off
        self.horizontalHeader().sectionResized.connect(lambda *_: self.resizeRowsToContents())
        header = self.horizontalHeader()
        header.setMinimumSectionSize(40)
        for col, width in ((0, 84), (2, 68), (3, 78), (4, 58), (5, 82)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(col, width)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setStyleSheet(f"QTableWidget {{ border: 1px solid {BORDER}; }}")

    def set_rules(self, rules: list[dict]) -> None:
        """rules: dicts with status, title, value, unit, target, view, ref, instruction."""
        self.setRowCount(len(rules))
        for row, r in enumerate(rules):
            status = r["status"]
            chip = QTableWidgetItem(STATUS_LABELS[status])
            chip.setForeground(QColor("white"))
            chip.setBackground(QColor(STATUS_COLOURS[status]))
            chip.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            title = QTableWidgetItem(r["title"])
            if r.get("instruction"):
                title.setToolTip(f"“{r['instruction']}”")
            value = "" if r.get("value") is None else f"{r['value']:.0f} {r.get('unit', '')}".strip()
            ref = QTableWidgetItem(short_ref(r.get("ref") or ""))
            ref.setToolTip(r.get("ref") or "")
            cells = [chip, title, QTableWidgetItem(value), QTableWidgetItem(r.get("target") or ""),
                     QTableWidgetItem(r.get("view") or ""), ref]  # fmt: skip
            for col, item in enumerate(cells):
                self.setItem(row, col, item)
        self.resizeRowsToContents()


def short_ref(ref: str) -> str:
    """'LO 1.1.1 para 21' -> 'LO 1.1.1 ¶21'; 'standard practice (...)' -> 'std practice'."""
    if ref.startswith("standard practice"):
        return "std practice*"
    return ref.replace(" para ", " ¶")


def rule_rows(result) -> list[dict]:
    """PositionResult -> rows for RuleTable / storage / reports."""
    return [
        {
            "id": r.rule.id,
            "status": r.status,
            "title": r.rule.title,
            "instruction": r.rule.instruction,
            "value": r.value,
            "unit": r.rule.unit,
            "target": r.rule.target_text() if r.rule.measurable else "",
            "view": r.view or "",
            "ref": r.rule.ref,
        }
        for r in result.rules
    ]
