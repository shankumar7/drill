"""Cadets page: the roster."""

from __future__ import annotations

from backend.i18n import t as tr
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGridLayout,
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

from backend.media.cameras import ROLES, parse_device
from backend.store.db import Cadet, Store
from backend.store.photos import SIDE_TITLES, SIDES, delete_photos, load_photos, photo_count, save_photos, thumbnail_jpeg
from desktop.settings import Settings, data_dir
from desktop.widgets import CameraTile, to_pixmap


class PhotoSlot(QWidget):
    """One of the four photos: thumbnail plus capture and load buttons."""

    def __init__(self, side: str, on_capture) -> None:
        super().__init__()
        self.side = side
        self.image: np.ndarray | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        title = QLabel(tr(SIDE_TITLES[side]))
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setFixedSize(150, 150)
        self.view.setStyleSheet("background: #20261b; color: #cfd6bf; border-radius: 6px;")
        cap = QPushButton(tr('Capture'))
        cap.setObjectName("Primary")
        cap.clicked.connect(lambda: on_capture(self))
        load = QPushButton(tr('From file…'))
        load.clicked.connect(self._load)
        row = QHBoxLayout()
        row.addWidget(cap)
        row.addWidget(load)
        box.addWidget(title)
        box.addWidget(self.view)
        box.addLayout(row)
        self.set_image(None)

    def set_image(self, image: np.ndarray | None) -> None:
        self.image = image
        if image is None:
            self.view.clear()
            self.view.setText(tr('no photo'))
            return
        self.view.setPixmap(
            to_pixmap(image).scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )

    def _load(self) -> None:
        import cv2

        path, _ = QFileDialog.getOpenFileName(self, tr('{0} photo', tr(SIDE_TITLES[self.side])), "", "Images (*.jpg *.jpeg *.png *.bmp)")
        if path:
            image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                QMessageBox.warning(self, tr('Photo'), tr('That file is not a readable image.'))
            else:
                self.set_image(image)


class CadetDialog(QDialog):
    """Cadet details plus photos from four sides (front/face, left, right, back),
    taken with any connected camera and stored only on this PC."""

    def __init__(self, parent, cadet: Cadet | None = None, default_height: float = 172.0, settings: Settings | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('Edit cadet') if cadet else tr('Register cadet'))
        self.setMinimumSize(1000, 660)
        self.settings = settings or Settings.load()
        self.camera = None
        self.last_frame: np.ndarray | None = None
        root = QHBoxLayout(self)

        left = QVBoxLayout()
        form = QFormLayout()
        self.name = QLineEdit(cadet.name if cadet else "")
        self.number = QLineEdit(cadet.number or "" if cadet else "")
        self.unit = QLineEdit(cadet.unit or "" if cadet else "")
        self.height = QDoubleSpinBox()
        self.height.setRange(120, 220)
        self.height.setSuffix(" cm")
        self.height.setValue(cadet.height_cm if cadet else default_height)
        form.addRow(tr('Name'), self.name)
        form.addRow(tr('Number'), self.number)
        form.addRow(tr('Unit'), self.unit)
        form.addRow(tr('Height'), self.height)
        hint = QLabel(tr('Height sets the measurement scale for single-camera footage.'))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        left.addLayout(form)

        cam_row = QHBoxLayout()
        self.cam_choice = QComboBox()
        seen = set()
        for role in ROLES:
            dev = self.settings.cameras.get(role, "").strip()
            if dev and dev not in seen:
                seen.add(dev)
                self.cam_choice.addItem(tr('{0} camera ({1})', role, dev), dev)
        for i in range(4):
            if str(i) not in seen:
                self.cam_choice.addItem(tr('USB camera {0}', i), str(i))
        self.cam_btn = QPushButton(tr('Start camera'))
        self.cam_btn.clicked.connect(self._toggle_camera)
        cam_row.addWidget(self.cam_choice, 1)
        cam_row.addWidget(self.cam_btn)
        left.addLayout(cam_row)
        self.preview = CameraTile("photo")
        self.preview.setMinimumSize(320, 240)
        left.addWidget(self.preview, 1)
        tip = QLabel(tr('Turn the cadet to each side and press Capture under that photo. Photos are stored only on this PC.'))
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        left.addWidget(tip)
        root.addLayout(left, 1)

        right = QVBoxLayout()
        grid = QGridLayout()
        self.slots: dict[str, PhotoSlot] = {}
        existing = load_photos(data_dir(), cadet.id) if cadet else {}
        for i, side in enumerate(SIDES):
            slot = PhotoSlot(side, self._capture)
            slot.set_image(existing.get(side))
            grid.addWidget(slot, i // 2, i % 2)
            self.slots[side] = slot
        right.addLayout(grid)
        right.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        right.addWidget(buttons)
        root.addLayout(right)

        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._tick)
        self.finished.connect(lambda _r: self._stop_camera())

    # camera -----------------------------------------------------------------
    def _toggle_camera(self) -> None:
        if self.camera is not None:
            self._stop_camera()
            return
        from backend.media.sources import LiveCameraSource

        dev = self.cam_choice.currentData()
        role = next((r for r in ROLES if self.settings.cameras.get(r, "").strip() == dev), None)
        kwargs = self.settings.camera_kwargs(role) if role else {}
        try:
            self.camera = LiveCameraSource(parse_device(dev), "photo", **kwargs)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, tr('Camera'), tr('{0}\n\nIf the Record or Evaluate page is using this camera, disconnect it there first.', exc))
            return
        self.cam_btn.setText(tr('Stop camera'))
        self.timer.start()

    def _stop_camera(self) -> None:
        self.timer.stop()
        if self.camera is not None:
            self.camera.close()
            self.camera = None
        self.cam_btn.setText(tr('Start camera'))

    def _tick(self) -> None:
        frame = self.camera.latest() if self.camera else None
        if frame is not None:
            self.last_frame = frame.image
            self.preview.show_frame(frame.image)

    def _capture(self, slot: PhotoSlot) -> None:
        if self.camera is None or self.last_frame is None:
            QMessageBox.information(self, tr('Capture'), tr('Start the camera first (or use From file…).'))
            return
        slot.set_image(self.last_frame.copy())

    # result -----------------------------------------------------------------
    def _accept(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, tr('Name required'), tr("Enter the cadet's name."))
            return
        missing = [tr(SIDE_TITLES[s]) for s, slot in self.slots.items() if slot.image is None]
        if missing and self.settings.require_all_photos:
            QMessageBox.warning(self, tr('Photos required'), tr('Take all four photos first. Missing: {0}.', ', '.join(missing)))
            return
        if missing and QMessageBox.question(
            self, "Photos missing", f"No photo yet for: {', '.join(missing)}.\n\nSave the cadet anyway?"
        ) != QMessageBox.StandardButton.Yes:  # fmt: skip
            return
        self.accept()

    def values(self) -> dict:
        values = {
            "name": self.name.text().strip(),
            "number": self.number.text().strip() or None,
            "unit": self.unit.text().strip() or None,
            "height_cm": self.height.value(),
        }
        front = self.slots["front"].image
        if front is not None:
            values["photo"] = thumbnail_jpeg(front)
        return values

    def photos(self) -> dict[str, np.ndarray]:
        return {s: slot.image for s, slot in self.slots.items() if slot.image is not None}


class CadetsPage(QWidget):
    changed = Signal()

    def __init__(self, store: Store, default_height: float, settings: Settings | None = None) -> None:
        super().__init__()
        self.settings = settings
        self.store = store
        self.default_height = default_height
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Cadets'))
        title.setObjectName("PageTitle")
        root.addWidget(title)
        bar = QHBoxLayout()
        add = QPushButton(tr('Register cadet'))
        add.setObjectName("Primary")
        add.clicked.connect(self._add)
        edit = QPushButton(tr('Edit'))
        edit.clicked.connect(self._edit)
        delete = QPushButton(tr('Delete'))
        delete.clicked.connect(self._delete)
        legacy = QPushButton(tr('Import from old app…'))
        legacy.clicked.connect(self._import_legacy)
        for w in (add, edit, delete):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(legacy)
        root.addLayout(bar)
        self.table = QTableWidget(0, 6)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels([tr('Name'), tr('Number'), tr('Unit'), tr('Height (cm)'), tr('Photos'), tr('Evaluations')])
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
            photos = photo_count(data_dir(), c.id)
            cells = [c.name, c.number or "", c.unit or "", f"{c.height_cm:.0f}", f"{photos}/4", str(counts.get(c.id, 0))]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(256, c.id)
                self.table.setItem(row, col, item)

    def _selected(self) -> int | None:
        items = self.table.selectedItems()
        return items[0].data(256) if items else None

    def _add(self) -> None:
        dlg = CadetDialog(self, default_height=self.default_height, settings=self.settings)
        if dlg.exec():
            cid = self.store.add_cadet(**dlg.values())
            save_photos(data_dir(), cid, dlg.photos())
            self.refresh()
            self.changed.emit()

    def _edit(self) -> None:
        cid = self._selected()
        if cid is None:
            return
        dlg = CadetDialog(self, self.store.cadet(cid), settings=self.settings)
        if dlg.exec():
            self.store.update_cadet(cid, **dlg.values())
            save_photos(data_dir(), cid, dlg.photos())
            self.refresh()
            self.changed.emit()

    def _delete(self) -> None:
        cid = self._selected()
        if cid is None:
            return
        cadet = self.store.cadet(cid)
        if QMessageBox.question(self, "Delete cadet", f"Delete {cadet.name} and their photos? Their past results stay in History.") == QMessageBox.StandardButton.Yes:
            self.store.delete_cadet(cid)
            try:
                delete_photos(data_dir(), cid)
            except OSError as exc:  # the cadet is gone; leftover files are not worth stopping for
                QMessageBox.warning(self, tr('Photos'), tr('{0} was deleted, but the photo folder could not be removed:\n{1}', cadet.name, exc))
            self.refresh()
            self.changed.emit()

    def _import_legacy(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('Old app database (cadets.db)'), "", "SQLite (*.db)")
        if path:
            n = self.store.import_legacy(path)
            QMessageBox.information(self, tr('Import'), tr('Imported {0} cadet(s). PINs from the old app are not imported.', n))
            self.refresh()
            self.changed.emit()
