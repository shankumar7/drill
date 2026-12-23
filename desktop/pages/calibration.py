"""Calibration page: click four floor marks per camera."""

from __future__ import annotations

from backend.i18n import t as tr
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from backend.calibration.floor import MARK_NAMES, calibrate_rectangle
from backend.media.cameras import ROLES, open_capture, orient, parse_device
from desktop.settings import Settings, data_dir
from desktop.widgets import CameraTile

COLOURS = [(60, 200, 90), (40, 170, 230), (230, 120, 50), (200, 60, 200)]


def calibration_dir() -> Path:
    path = data_dir() / "calibration"
    path.mkdir(parents=True, exist_ok=True)
    return path


class ClickableTile(CameraTile):
    """Camera tile that reports clicks in image pixel coordinates."""

    def __init__(self, title: str, on_click) -> None:
        super().__init__(title)
        self.on_click = on_click
        self.image_size: tuple[int, int] | None = None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pix = self.pixmap()
        if self.image_size is None or pix is None or pix.isNull():
            return
        w, h = self.image_size
        # the pixmap is centred in the label
        ox = (self.width() - pix.width()) / 2
        oy = (self.height() - pix.height()) / 2
        x = (event.position().x() - ox) * w / pix.width()
        y = (event.position().y() - oy) * h / pix.height()
        if 0 <= x < w and 0 <= y < h:
            self.on_click(float(x), float(y))


class CalibrationPage(QWidget):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.image: np.ndarray | None = None
        self.image_role = ""  # the camera this picture came from: the marks belong to it alone
        self.orientation = {"rotation": 0, "mirror": False}  # applied to the picture being clicked
        self.points: list[tuple[float, float]] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Floor calibration'))
        title.setObjectName("PageTitle")
        root.addWidget(title)
        help_text = QLabel(
            tr('Place four markers at the corners of a measured rectangle on the parade ground. For each camera, load a frame and click the markers in order: 1 front-right, 2 front-left, 3 rear-left, 4 rear-right (“front” = the side the squad faces). Do this once after the cameras are mounted. Click the same four physical markers in both cameras: with both calibrated, live mode uses the floor position to follow the same cadet in each, and measures height.')
        )
        help_text.setWordWrap(True)
        help_text.setObjectName("Muted")
        root.addWidget(help_text)

        bar = QHBoxLayout()
        form = QFormLayout()
        self.camera = QComboBox()
        self.camera.addItems(list(ROLES))
        self.camera.setEditable(True)
        self.camera.currentTextChanged.connect(self._role_changed)
        self.width = QDoubleSpinBox()
        self.width.setRange(50, 5000)
        self.width.setValue(200)
        self.width.setSuffix(tr(' cm wide'))
        self.depth = QDoubleSpinBox()
        self.depth.setRange(50, 5000)
        self.depth.setValue(200)
        self.depth.setSuffix(tr(' cm deep'))
        form.addRow(tr('Camera'), self.camera)
        form.addRow(tr('Rectangle'), self.width)
        form.addRow("", self.depth)
        bar.addLayout(form)
        buttons = QVBoxLayout()
        grab = QPushButton(tr('Grab frame from live camera'))
        grab.clicked.connect(self._grab_live)
        load = QPushButton(tr('Load frame from video or image…'))
        load.clicked.connect(self._load_file)
        undo = QPushButton(tr('Undo last point'))
        undo.clicked.connect(self._undo)
        self.save_btn = QPushButton(tr('Save calibration'))
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self._save)
        for b in (grab, load, undo, self.save_btn):
            buttons.addWidget(b)
        bar.addLayout(buttons)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        bar.addWidget(self.status, 1)
        root.addLayout(bar)

        self.tile = ClickableTile("calibration", self._clicked)
        root.addWidget(self.tile, 1)
        self.saved = QLabel("")
        self.saved.setObjectName("Muted")
        root.addWidget(self.saved)
        self._refresh_saved()
        self._update()

    def _refresh_saved(self) -> None:
        names = sorted(p.stem for p in calibration_dir().glob("*.yaml"))
        self.saved.setText(tr('Calibrated cameras: ') + (", ".join(names) if names else tr('none yet')) + f"   ({calibration_dir()})")

    def _role_changed(self, text: str) -> None:
        """Another camera was chosen: the picture and marks on screen are not from it."""
        if self.image is not None and text.strip() != self.image_role:
            self.image, self.points, self.tile.image_size = None, [], None
            self._update()

    def set_image(self, image: np.ndarray) -> None:
        self.image = image
        self.image_role = self.camera.currentText().strip()
        self.points = []
        self.tile.image_size = (image.shape[1], image.shape[0])
        self._update()

    def _grab_live(self) -> None:
        role = self.camera.currentText().strip()
        dev = self.settings.cameras.get(role, "").strip()
        if not dev:
            QMessageBox.information(self, tr('No camera'), tr("No camera is assigned as '{0}'. Assign it on the Cameras page first.", role))
            return
        cap = open_capture(parse_device(dev))
        ok, frame = cap.read()
        cap.release()
        if not ok:
            QMessageBox.warning(self, tr('Camera'), tr('Could not read from camera {0}.', dev))
            return
        kw = self.settings.camera_kwargs(role)
        self.orientation = {"rotation": kw["rotation"], "mirror": kw["mirror"]}
        self.set_image(orient(frame, kw["rotation"], kw["mirror"]))

    def _load_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('Video or image'), "", "Media (*.mp4 *.avi *.mov *.mkv *.jpg *.jpeg *.png)")
        if not path:
            return
        if path.lower().endswith((".jpg", ".jpeg", ".png")):
            image = cv2.imread(path)
        else:
            cap = cv2.VideoCapture(path)
            ok, image = cap.read()
            cap.release()
            image = image if ok else None
        if image is None:
            QMessageBox.warning(self, tr('Load'), tr('Could not read that file.'))
            return
        role = Path(path).stem if not path.lower().endswith((".jpg", ".jpeg", ".png")) else self.camera.currentText().strip()
        self.camera.setEditText(role)
        kwargs = self.settings.camera_kwargs(role)
        self.orientation = {"rotation": kwargs["rotation"], "mirror": kwargs["mirror"]}
        image = orient(image, kwargs["rotation"], kwargs["mirror"])
        self.set_image(image)

    def _clicked(self, x: float, y: float) -> None:
        if len(self.points) < 4:
            self.points.append((x, y))
            self._update()

    def _undo(self) -> None:
        if self.points:
            self.points.pop()
            self._update()

    def _update(self) -> None:
        if self.image is None:
            self.tile.clear_frame(tr('Load a frame to start'))
            self.status.setText("")
            self.save_btn.setEnabled(False)
            return
        img = self.image.copy()
        scale = max(1, int(round(max(img.shape[:2]) / 600)))
        for i, (x, y) in enumerate(self.points):
            cv2.circle(img, (int(x), int(y)), 7 * scale, COLOURS[i], -1, cv2.LINE_AA)
            cv2.putText(img, f"{i + 1} {MARK_NAMES[i]}", (int(x) + 10 * scale, int(y) - 8 * scale),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6 * scale, COLOURS[i], 2 * scale, cv2.LINE_AA)  # fmt: skip
        if len(self.points) == 4:
            pts = np.array(self.points, np.int32)
            cv2.polylines(img, [pts], True, (240, 240, 240), 2 * scale, cv2.LINE_AA)
        self.tile.show_frame(img)
        n = len(self.points)
        self.status.setText(tr('Click mark {0}: {1}', n + 1, MARK_NAMES[n]) if n < 4 else tr('All four marks set. Save the calibration.'))
        self.save_btn.setEnabled(n == 4)

    def _save(self) -> None:
        try:
            role = self.image_role
            cal = calibrate_rectangle(role, self.points, self.width.value(), self.depth.value())
            cal.mapper.width = int(self.image.shape[1])
            cal.mapper.height = int(self.image.shape[0])
            cal.mapper.rotation = self.orientation["rotation"]
            cal.mapper.mirror = self.orientation["mirror"]
        except ValueError as exc:
            QMessageBox.warning(self, tr('Calibration'), str(exc))
            return
        try:
            cal.save(calibration_dir())
        except OSError as exc:
            QMessageBox.warning(self, tr('Calibration'), tr('The calibration could not be saved; the earlier one, if any, is unchanged:\n{0}', exc))
            return
        self.status.setText(
            tr('Saved {0}. Four marks fit the mapping exactly, so check it: stand on a known spot and check that live mode keeps the same person locked in both cameras and shows a sensible height.', cal.camera)
        )
        self._refresh_saved()
