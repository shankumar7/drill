"""Cadets page: the roster."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.store.db import Cadet, Store


class CadetDialog(QDialog):
    def __init__(self, parent, cadet: Cadet | None = None, default_height: float = 172.0) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit cadet" if cadet else "Add cadet")
        form = QFormLayout(self)
        self.name = QLineEdit(cadet.name if cadet else "")
        self.number = QLineEdit(cadet.number or "" if cadet else "")
        self.unit = QLineEdit(cadet.unit or "" if cadet else "")
        self.height = QDoubleSpinBox()
        self.height.setRange(120, 220)
        self.height.setSuffix(" cm")
        self.height.setValue(cadet.height_cm if cadet else default_height)
        form.addRow("Name", self.name)
        form.addRow("Number", self.number)
        form.addRow("Unit", self.unit)
        form.addRow("Height", self.height)
        hint = QLabel("Height sets the measurement scale for single-camera footage.")
        hint.setObjectName("Muted")
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _accept(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, "Name required", "Enter the cadet's name.")
            return
        self.accept()

    def values(self) -> dict:
        return {
            "name": self.name.text().strip(),
            "number": self.number.text().strip() or None,
            "unit": self.unit.text().strip() or None,
            "height_cm": self.height.value(),
        }


class CadetsPage(QWidget):
    changed = Signal()

    def __init__(self, store: Store, default_height: float) -> None:
        super().__init__()
        self.store = store
        self.default_height = default_height
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel("Cadets")
        title.setObjectName("PageTitle")
        root.addWidget(title)
        bar = QHBoxLayout()
        add = QPushButton("Add cadet")
        add.setObjectName("Primary")
        add.clicked.connect(self._add)
        edit = QPushButton("Edit")
        edit.clicked.connect(self._edit)
        delete = QPushButton("Delete")
        delete.clicked.connect(self._delete)
        legacy = QPushButton("Import from old app…")
        legacy.clicked.connect(self._import_legacy)
        for w in (add, edit, delete):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(legacy)
        root.addLayout(bar)
        self.table = QTableWidget(0, 5)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels(["Name", "Number", "Unit", "Height (cm)", "Evaluations"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(self._edit)
        root.addWidget(self.table, 1)
        self.refresh()

    def refresh(self) -> None:
        cadets = self.store.cadets()
        counts: dict[int, int] = {}
        for r in self.store.results():
            if r["cadet_id"] is not None:
                counts[r["cadet_id"]] = counts.get(r["cadet_id"], 0) + 1
        self.table.setRowCount(len(cadets))
        for row, c in enumerate(cadets):
            cells = [c.name, c.number or "", c.unit or "", f"{c.height_cm:.0f}", str(counts.get(c.id, 0))]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(256, c.id)
                self.table.setItem(row, col, item)

    def _selected(self) -> int | None:
        items = self.table.selectedItems()
        return items[0].data(256) if items else None

    def _add(self) -> None:
        dlg = CadetDialog(self, default_height=self.default_height)
        if dlg.exec():
            self.store.add_cadet(**dlg.values())
            self.refresh()
            self.changed.emit()

    def _edit(self) -> None:
        cid = self._selected()
        if cid is None:
            return
        dlg = CadetDialog(self, self.store.cadet(cid))
        if dlg.exec():
            self.store.update_cadet(cid, **dlg.values())
            self.refresh()
            self.changed.emit()

    def _delete(self) -> None:
        cid = self._selected()
        if cid is None:
            return
        cadet = self.store.cadet(cid)
        if QMessageBox.question(self, "Delete cadet", f"Delete {cadet.name}? Their past results stay in History.") == QMessageBox.StandardButton.Yes:
            self.store.delete_cadet(cid)
            self.refresh()
            self.changed.emit()

    def _import_legacy(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Old app database (cadets.db)", "", "SQLite (*.db)")
        if path:
            n = self.store.import_legacy(path)
            QMessageBox.information(self, "Import", f"Imported {n} cadet(s). PINs from the old app are not imported.")
            self.refresh()
            self.changed.emit()
