"""Settings page."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from backend.drill.march import PACE_RATES
from desktop.settings import Settings, data_dir

try:
    import torch

    _GPU = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
except Exception:  # pragma: no cover
    _GPU = None


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        general = QGroupBox("General")
        g = QFormLayout(general)
        self.instructor = QLineEdit(settings.instructor)
        self.unit = QLineEdit(settings.unit)
        self.height = QDoubleSpinBox()
        self.height.setRange(120, 220)
        self.height.setSuffix(" cm")
        self.height.setValue(settings.default_height_cm)
        g.addRow("Instructor", self.instructor)
        g.addRow("Unit", self.unit)
        g.addRow("Default cadet height", self.height)
        self.pace = QComboBox()
        for label, rate in PACE_RATES.items():
            self.pace.addItem(label, rate)
        self.pace.setCurrentIndex(max(self.pace.findData(int(settings.paces_per_min)), 0))
        g.addRow("Quick-march standard", self.pace)
        root.addWidget(general)

        model = QGroupBox("Pose model")
        m = QFormLayout(model)
        self.model = QComboBox()
        self.model.addItem("Automatic (RTMPose with feet if available, else YOLO11)", "auto")
        self.model.addItem("RTMPose body + feet (heels and toes)", "rtmpose")
        self.model.addItem("YOLO11 pose (17 points, no heels/toes)", "yolo")
        self.model.setCurrentIndex(max(self.model.findData(settings.pose_model), 0))
        self.weights = QComboBox()
        self.weights.setEditable(True)
        self.weights.addItems(["yolo11m-pose.pt", "yolo11s-pose.pt", "yolo11n-pose.pt", "yolo11l-pose.pt"])
        self.weights.setCurrentText(settings.yolo_weights)
        self.device = QComboBox()
        for label, value in (("Automatic", "auto"), ("NVIDIA GPU (CUDA)", "cuda"), ("CPU", "cpu")):
            self.device.addItem(label, value)
        self.device.setCurrentIndex(max(self.device.findData(settings.device), 0))
        gpu = QLabel(f"GPU detected: {_GPU}" if _GPU else "No CUDA GPU detected: running on CPU (slower).")
        gpu.setObjectName("Muted")
        m.addRow("Model", self.model)
        m.addRow("YOLO weights", self.weights)
        m.addRow("Device", self.device)
        m.addRow(gpu)
        root.addWidget(model)

        cams = QGroupBox("Live cameras (USB index such as 0, 1, … or a stream URL such as rtsp://…)")
        c = QFormLayout(cams)
        self.cameras = {}
        for view in ("front", "side", "back", "corner"):
            edit = QLineEdit(settings.cameras.get(view, ""))
            edit.setPlaceholderText("not used")
            self.cameras[view] = edit
            c.addRow(view.capitalize(), edit)
        root.addWidget(cams)

        save = QPushButton("Save settings")
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        root.addWidget(save)
        where = QLabel(f"Data folder: {data_dir()}")
        where.setObjectName("Muted")
        root.addWidget(where)
        self.status = QLabel("")
        root.addWidget(self.status)
        root.addStretch(1)

    def _save(self) -> None:
        s = self.settings
        s.instructor = self.instructor.text().strip()
        s.unit = self.unit.text().strip()
        s.default_height_cm = self.height.value()
        s.paces_per_min = float(self.pace.currentData())
        s.pose_model = self.model.currentData()
        s.yolo_weights = self.weights.currentText().strip() or "yolo11m-pose.pt"
        s.device = self.device.currentData()
        s.cameras = {view: edit.text().strip() for view, edit in self.cameras.items()}
        s.save()
        self.status.setText("Saved.")
        self.saved.emit()
