"""Squad page: every cadet at once, with persistent identities."""

from __future__ import annotations

from pathlib import Path

import cv2
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QListWidget,
    QListWidgetItem,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt

from backend.drill.rules import POSITION_TITLES, Position
from backend.store.db import Store
from desktop import overlay
from desktop.threads import retire
from desktop.pages.calibration import calibration_dir
from desktop.settings import Settings
from desktop.squad_worker import SquadWorker
from desktop.theme import STATUS_COLOURS, VERDICT_COLOURS
from desktop.widgets import CameraTile


class SquadPage(QWidget):
    def __init__(self, store: Store, settings: Settings) -> None:
        super().__init__()
        self.store = store
        self.settings = settings
        self.worker: SquadWorker | None = None
        self.tiles: dict[str, CameraTile] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel("Squad")
        title.setObjectName("PageTitle")
        root.addWidget(title)
        intro = QLabel(
            "Evaluates every cadet at once. Needs the cameras calibrated (Calibration page). Fall the squad in, "
            "press Roll call: cadets are named in roster order, front rank first, starting from the right marker."
        )
        intro.setWordWrap(True)
        intro.setObjectName("Muted")
        root.addWidget(intro)

        bar = QHBoxLayout()
        self.source = QComboBox()
        self.source.addItems(["Live cameras", "Recorded folder…"])
        self.position = QComboBox()
        for p in Position:
            self.position.addItem(POSITION_TITLES[p], p)
        self.ranks = QSpinBox()
        self.ranks.setRange(1, 4)
        self.ranks.setValue(2)
        self.ranks.setPrefix("Ranks: ")
        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("Primary")
        self.start_btn.clicked.connect(self._toggle)
        self.roll_btn = QPushButton("Roll call")
        self.roll_btn.clicked.connect(self._roll_call)
        self.roll_btn.setEnabled(False)
        for w in (self.source, self.position, self.ranks, self.roll_btn):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.start_btn)
        root.addLayout(bar)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        root.addWidget(self.status)

        split = QSplitter(Qt.Orientation.Horizontal)
        grid_host = QWidget()
        self.grid = QGridLayout(grid_host)
        self.grid.setSpacing(8)
        split.addWidget(grid_host)
        self.table = QTableWidget(0, 7)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels(["Slot", "Cadet", "Cams", "Position", "Score", "Result", "Needs work on"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        split.addWidget(self.table)
        split.setSizes([800, 600])
        root.addWidget(split, 1)

    def _position(self) -> Position:
        return Position(self.position.currentData())

    def _toggle(self) -> None:
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
            retire(self.worker)
            self.worker = None
            self.start_btn.setText("Start")
            self.roll_btn.setEnabled(False)
            return
        cams = sorted(p.stem for p in calibration_dir().glob("*.yaml"))
        if not cams:
            QMessageBox.information(self, "Calibrate first", "No cameras are calibrated yet. Use the Calibration page.")
            return
        recorded = None
        if self.source.currentIndex() == 1:
            folder = QFileDialog.getExistingDirectory(self, "Folder with one video per camera (named like the cameras)")
            if not folder:
                return
            recorded = Path(folder)
        self._make_tiles(cams)
        self.worker = SquadWorker(calibration_dir(), self.settings, self._position(), recorded)
        self.worker.frames.connect(self._on_frames)
        self.worker.table.connect(self._on_table)
        self.worker.status.connect(self.status.setText)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()
        self.start_btn.setText("Stop")
        self.roll_btn.setEnabled(True)

    def _make_tiles(self, cams: list[str]) -> None:
        for tile in self.tiles.values():
            tile.setParent(None)
        self.tiles = {c: CameraTile(c) for c in cams}
        for i, c in enumerate(cams):
            self.grid.addWidget(self.tiles[c], i // 2, i % 2)

    def _present_cadets(self, cadets):
        """Ask which roster cadets are on parade (absent cadets would shift every name)."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Roll call: who is on parade?")
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel("Untick absent cadets. The rest fall in in this order, front rank first, from the right marker."))
        lst = QListWidget()
        for c in cadets:
            item = QListWidgetItem(c.name + (f"  ({c.number})" if c.number else ""))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            lst.addItem(item)
        layout.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if not dlg.exec():
            return None
        return [c for i, c in enumerate(cadets) if lst.item(i).checkState() == Qt.CheckState.Checked]

    def _roll_call(self) -> None:
        if self.worker is None:
            return
        cadets = self.store.cadets()
        if not cadets:
            QMessageBox.information(self, "Roll call", "Add the cadets on the Cadets page first.")
            return
        present = self._present_cadets(cadets)
        if not present:
            return
        ranks = self.ranks.value()
        per_rank = -(-len(present) // ranks)
        names, order = {}, []
        for i, c in enumerate(present):
            slot = f"R{i // per_rank + 1}-F{i % per_rank + 1}"
            names[slot] = c.name
            order.append(f"{slot}: {c.name}")
        self.worker.request_roll_call(names, ranks, {c.name: c.height_cm for c in present})
        self.status.setText(f"Roll call requested for {len(present)} cadets. Fall-in order: " + ", ".join(order))

    def _on_frames(self, frames: dict) -> None:
        colours = {"pass": overlay.GOOD, "fail": overlay.BAD, None: (200, 200, 200)}
        for cam, (image, marks) in frames.items():
            tile = self.tiles.get(cam)
            if tile is None:
                continue
            img = image
            scale = max(0.6, image.shape[0] / 900)
            for pose, label, status in marks:
                img = overlay.draw(img, pose)
                x, y = (int(v) for v in pose.bbox[:2])
                (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
                top = max(0, y - th - 14)
                cv2.rectangle(img, (x, top), (x + tw + 12, top + th + 12), (30, 35, 24), -1)
                cv2.putText(img, label, (x + 6, top + th + 5), cv2.FONT_HERSHEY_SIMPLEX, scale, colours[status], 2, cv2.LINE_AA)
            tile.show_frame(overlay.draw(img, None, label=cam.upper()))

    def _on_table(self, rows: list[dict]) -> None:
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            score = "–" if r["score"] is None else f"{r['score']:.0f}"
            cams = str(r["cameras"]) if r.get("visible", True) else "out of view"
            cells = [r["slot"], r["name"] or f"#{r['id']}", cams, r["position"], score, r.get("verdict", ""), ", ".join(r["failing"])]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if not r.get("visible", True):
                    item.setForeground(QColor("#9a9d92"))
                if col in (4, 5) and r.get("verdict"):
                    item.setForeground(QColor(VERDICT_COLOURS.get(r["verdict"], STATUS_COLOURS["fail"])))
                self.table.setItem(i, col, item)
        self.table.resizeColumnsToContents()

    def _on_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Squad mode", message)

    def _on_finished(self) -> None:
        retire(self.worker)
        self.worker = None
        self.start_btn.setText("Start")
        self.roll_btn.setEnabled(False)

    def shutdown(self) -> None:
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
