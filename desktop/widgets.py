"""Reusable widgets: camera tile, score badge, rule table."""

from __future__ import annotations

from backend.i18n import t as tr
import numpy as np
from PySide6.QtCore import QSize, Qt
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
    QWidget,
)

from desktop.theme import BORDER, MUTED, STATUS_COLOURS, STATUS_LABELS, VERDICT_COLOURS


def to_pixmap(image_bgr: np.ndarray) -> QPixmap:
    rgb = np.ascontiguousarray(image_bgr[:, :, ::-1])
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy())


LANDSCAPE = 16 / 9


class CameraGrid(QWidget):
    """Camera tiles kept in the shape of their pictures (landscape until one arrives), placed side
    by side or one above the other, whichever makes the pictures bigger."""

    SPACING = 8

    def __init__(self, tiles: list) -> None:
        super().__init__()
        self.tiles = list(tiles)
        for tile in self.tiles:
            tile.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(320, 180)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(640, 360)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.arrange()

    def arrange(self) -> None:
        count, space = len(self.tiles), self.SPACING
        aspect = next((t.aspect for t in self.tiles if t.aspect), LANDSCAPE)
        best = (0.0, count)
        for columns in range(1, count + 1):
            rows = -(-count // columns)
            cell_w = (self.width() - (columns - 1) * space) / columns
            cell_h = (self.height() - (rows - 1) * space) / rows
            width = min(cell_w, cell_h * aspect)
            if width > best[0]:
                best = (width, columns)
        width, columns = best
        height = width / aspect
        rows = -(-count // columns)
        left = (self.width() - columns * width - (columns - 1) * space) / 2
        top = (self.height() - rows * height - (rows - 1) * space) / 2
        for i, tile in enumerate(self.tiles):
            x = left + (i % columns) * (width + space)
            y = top + (i // columns) * (height + space)
            tile.setGeometry(int(x), int(y), int(width), int(height))


class CameraTile(QLabel):
    """Shows one camera's frame, scaled to fit, keeping its aspect ratio."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        self._pixmap: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(160, 90)
        self.aspect: float | None = None  # width / height of the last picture
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet(f"background: #20261b; border-radius: 8px; color: {MUTED};")
        self.clear_frame()

    def clear_frame(self, text: str | None = None) -> None:
        self._pixmap = None
        self._set_aspect(None)
        self.setPixmap(QPixmap())
        self.setText(text or tr('{0} camera\nno video', tr(self.title.capitalize())))

    def show_frame(self, image_bgr: np.ndarray) -> None:
        self._pixmap = to_pixmap(image_bgr)
        self._set_aspect(image_bgr.shape[1] / image_bgr.shape[0])
        self._rescale()

    def _set_aspect(self, aspect: float | None) -> None:
        if aspect != self.aspect:
            self.aspect = aspect
            if isinstance(self.parentWidget(), CameraGrid):
                self.parentWidget().arrange()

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
        self.position = QLabel(tr('No evaluation yet'))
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
        self.position.setText(tr(title))
        self.score.setText("–" if score is None else f"{score:.0f}")
        colour = VERDICT_COLOURS.get(verdict, STATUS_COLOURS["fail"])
        self.verdict.setText(tr(verdict))
        self.verdict.setStyleSheet(f"font-size: 11pt; font-weight: 700; color: {colour};")
        self.score.setStyleSheet(f"font-size: 34pt; font-weight: 700; color: {colour};")
        self.detail.setText(detail)

    def clear(self, text: str | None = None) -> None:
        self.position.setText(text or tr("No evaluation yet"))
        self.score.setText("–")
        self.score.setStyleSheet("font-size: 34pt; font-weight: 700;")
        self.verdict.setText("")
        self.detail.setText("")


class RuleTable(QTableWidget):
    HEADERS = ("Result", "Check", "Measured", "Target", "Camera", "Précis")

    def __init__(self) -> None:
        super().__init__(0, len(self.HEADERS))
        self.setHorizontalHeaderLabels([tr(h) for h in self.HEADERS])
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
            chip = QTableWidgetItem(tr(STATUS_LABELS[status]))
            chip.setForeground(QColor("white"))
            chip.setBackground(QColor(STATUS_COLOURS[status]))
            chip.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            title = QTableWidgetItem(tr(r["title"]))
            if r.get("instruction"):
                title.setToolTip(f"“{tr(r['instruction'])}”")
            value = "" if r.get("value") is None else f"{r['value']:.0f} {r.get('unit', '')}".strip()
            ref = QTableWidgetItem(short_ref(r.get("ref") or ""))
            ref.setToolTip(r.get("ref") or "")
            cells = [chip, title, QTableWidgetItem(value), QTableWidgetItem(r.get("target") or ""),
                     QTableWidgetItem(tr(r.get("view") or "")), ref]  # fmt: skip
            for col, item in enumerate(cells):
                self.setItem(row, col, item)
        self.resizeRowsToContents()


def short_ref(ref: str) -> str:
    """'LO 1.1.1 para 21' -> 'LO 1.1.1 ¶21'; 'standard practice (...)' -> 'std practice'."""
    if ref.startswith("standard practice"):
        return tr('std practice*')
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


def coaching_html(coaching) -> str:
    """Coaching as rich text (shared by the Evaluate page and the PDF report)."""
    import html as _html

    from desktop.theme import OLIVE

    esc = _html.escape
    parts = [f"<p style='margin:0 0 6px 0;font-weight:600'>{esc(coaching.summary)}</p>"]
    if coaching.steps:
        items = []
        statuses = [c.status for c in coaching.corrections]
        for i, step in enumerate(coaching.steps):
            colour = STATUS_COLOURS.get(statuses[i] if i < len(statuses) else "fail", STATUS_COLOURS["fail"])
            items.append(
                f"<tr><td valign='top' style='color:white;background:{colour};font-weight:700;padding:2px 7px'>{i + 1}</td>"
                f"<td style='padding:2px 0 6px 8px'>{esc(step)}</td></tr>"
            )
        parts.append(f"<table cellspacing='0' cellpadding='0'>{''.join(items)}</table>")
    if coaching.good:
        parts.append(f"<p style='margin:6px 0 0 0;color:{STATUS_COLOURS['pass']}'>✓ {esc(', '.join(coaching.good))}</p>")
    if coaching.instructor_checks:
        parts.append(
            f"<p style='margin:4px 0 0 0;color:{STATUS_COLOURS['not_measurable']}'>{tr('Instructor to check: ')}"
            f"{esc(', '.join(coaching.instructor_checks))}</p>"
        )
    if coaching.not_seen:
        parts.append(f"<p style='margin:4px 0 0 0;color:{MUTED}'>{tr('Not seen by any camera: ')}{esc(', '.join(coaching.not_seen))}</p>")
    foot = esc(tr(coaching.source)) + (f" — {esc(coaching.note)}" if coaching.note else "")
    parts.append(f"<p style='margin:6px 0 0 0;color:{MUTED};font-size:8.5pt'><span style='color:{OLIVE}'>●</span> {foot}</p>")
    return "".join(parts)


class CoachPanel(QFrame):
    """'Path to perfect': the corrections for the current result, most important first."""

    def __init__(self) -> None:
        from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTextBrowser

        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        head = QHBoxLayout()
        self.title = QLabel(tr('Coach'))
        self.title.setStyleSheet("font-size: 11pt; font-weight: 700;")
        self.state = QLabel("")
        self.state.setObjectName("Muted")
        self.ask_btn = QPushButton(tr('✨ Ask AI coach'))
        self.ask_btn.setToolTip(tr('Let the local AI model on this PC phrase the coaching (Settings → AI coach).'))
        head.addWidget(self.title)
        head.addWidget(self.state, 1)
        head.addWidget(self.ask_btn)
        layout.addLayout(head)
        self.body = QTextBrowser()
        self.body.setOpenExternalLinks(False)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        self.body.setStyleSheet("background: transparent;")
        layout.addWidget(self.body, 1)
        self.clear()

    def clear(self, text: str | None = None) -> None:
        text = text or tr("Corrections towards a perfect position appear here after an evaluation.")
        self.title.setText(tr('Coach'))
        self.state.setText("")
        self.body.setHtml(f"<p style='color:{MUTED}'>{text}</p>")
        self.ask_btn.setEnabled(False)

    def show_coaching(self, coaching) -> None:
        self.title.setText(tr('Coach — path to a perfect {0}', coaching.position.split(' (')[0]))
        self.state.setText("")
        self.body.setHtml(coaching_html(coaching))

    def set_busy(self, busy: bool) -> None:
        self.state.setText(tr('AI coach is writing…') if busy else "")
        self.ask_btn.setEnabled(not busy)
