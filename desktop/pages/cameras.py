"""Cameras page: find cameras, preview them, and choose which is front and side."""

from __future__ import annotations

from backend.i18n import t as tr
import threading
import time

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from backend.media.cameras import ROLES, ROTATIONS, detect_usb_cameras, open_capture, orient, parse_device, validate_roles
from desktop.threads import retire
from desktop.settings import Settings
from desktop.widgets import CameraGrid, CameraTile


class DetectWorker(QThread):
    found = Signal(object)  # list[CameraInfo]

    def run(self) -> None:
        self.found.emit(detect_usb_cameras())


class PreviewWorker(QThread):
    """Reads a few frames per second from every listed device for the previews."""

    frame = Signal(str, object)  # device, image
    failed = Signal(str)  # device

    def __init__(self, devices: list[str]) -> None:
        super().__init__()
        self.devices = devices
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        caps = {}
        for dev in self.devices:
            cap = open_capture(parse_device(dev))
            if cap.isOpened():
                caps[dev] = cap
            else:
                self.failed.emit(dev)
        try:
            while not self._stop.is_set() and caps:
                for dev, cap in caps.items():
                    ok, image = cap.read()
                    if not ok:  # a video file used as a camera: loop it
                        cap.set(1, 0)
                        ok, image = cap.read()
                    if ok:
                        self.frame.emit(dev, image)
                self._stop.wait(0.25)
        finally:  # release all cameras at once (about a second each on DirectShow)
            closers = [threading.Thread(target=cap.release, daemon=True) for cap in caps.values()]
            for c in closers:
                c.start()
            for c in closers:
                c.join(5.0)


class CameraCard(QFrame):
    def __init__(self, device: str, role: str, rotation: int, mirror: bool, on_remove) -> None:
        super().__init__()
        self.device = device
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        title = QHBoxLayout()
        name = QLabel(tr('USB camera {0}', device) if device.isdigit() else device.replace("\\", "/").rsplit("/", 1)[-1])
        name.setStyleSheet("font-weight: 600;")
        name.setToolTip(device)
        remove = QPushButton(tr('Remove'))
        remove.setToolTip(tr('Remove from this list'))
        remove.clicked.connect(lambda: on_remove(self))
        title.addWidget(name, 1)
        title.addWidget(remove)
        layout.addLayout(title)
        self.tile = CameraTile(device)
        self.tile.setMinimumSize(220, 124)
        self.tile.clear_frame(tr('Waiting for picture…'))
        layout.addWidget(CameraGrid([self.tile]), 1)
        row = QHBoxLayout()
        self.role = QComboBox()
        self.role.addItem(tr('Not used'), "")
        for r in ROLES:
            self.role.addItem(tr(r.capitalize()), r)
        self.role.setCurrentIndex(max(self.role.findData(role), 0))
        self.previous_role = self.role.currentData()
        self.rotation = QComboBox()
        for deg in ROTATIONS:
            self.rotation.addItem(tr('Rotate {0}°', deg), deg)
        self.rotation.setCurrentIndex(max(self.rotation.findData(rotation), 0))
        self.mirror = QCheckBox(tr('Mirror'))
        self.mirror.setChecked(mirror)
        row.addWidget(QLabel(tr('Role')))
        row.addWidget(self.role, 1)
        row.addWidget(self.rotation)
        row.addWidget(self.mirror)
        layout.addLayout(row)

    def show_image(self, image) -> None:
        from desktop.overlay import draw

        role = self.role.currentData()
        label = role.upper() if role else tr('NOT USED')
        self.tile.show_frame(draw(orient(image, self.rotation.currentData(), self.mirror.isChecked()), None, label=label))


class CamerasPage(QWidget):
    saved = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.cards: dict[str, CameraCard] = {}
        self.preview: PreviewWorker | None = None
        self.detector: DetectWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Cameras'))
        title.setObjectName("PageTitle")
        root.addWidget(title)
        intro = QLabel(
            tr("Choose which camera is the front camera and which is the side camera (on the cadet's right). Swap them at any time with the dropdowns. Rotate or mirror a camera that is mounted on its side or shows a mirror image. A video file can stand in for a camera (it plays in a loop), which is useful for demonstrations.")
        )
        intro.setWordWrap(True)
        intro.setObjectName("Muted")
        root.addWidget(intro)

        bar = QHBoxLayout()
        self.detect_btn = QPushButton(tr('Detect USB cameras'))
        self.detect_btn.clicked.connect(self._detect)
        self.url = QLineEdit()
        self.url.setPlaceholderText(tr('rtsp://… , http://phone-ip:8080/video , or a video file'))
        add = QPushButton(tr('Add'))
        add.clicked.connect(self._add_url)
        browse = QPushButton(tr('Video file…'))
        browse.clicked.connect(self._browse)
        self.save_btn = QPushButton(tr('Save camera roles'))
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self._save)
        bar.addWidget(self.detect_btn)
        bar.addWidget(self.url, 1)
        bar.addWidget(add)
        bar.addWidget(browse)
        bar.addWidget(self.save_btn)
        root.addLayout(bar)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        root.addWidget(self.status)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        self.grid = QGridLayout(host)
        self.grid.setSpacing(12)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)
        self.summary = QLabel("")
        root.addWidget(self.summary)
        self._load_from_settings()

    # ---------------------------------------------------------------- cards

    def _load_from_settings(self) -> None:
        for role, dev in self.settings.cameras.items():
            if dev.strip():
                self._add_card(dev.strip(), role)
        self._update_summary()

    def _add_card(self, device: str, role: str = "") -> None:
        if device in self.cards:
            if role:
                self.cards[device].role.setCurrentIndex(self.cards[device].role.findData(role))
            return
        card = CameraCard(
            device,
            role,
            int(self.settings.camera_rotation.get(role, 0)) if role else 0,
            bool(self.settings.camera_mirror.get(role, False)) if role else False,
            self._remove_card,
        )
        card.role.currentIndexChanged.connect(lambda _=0, c=card: self._role_changed(c))
        self.cards[device] = card
        self._relayout()

    def _role_changed(self, card: CameraCard) -> None:
        """Giving a camera a role another camera has swaps the two cameras' roles."""
        new = card.role.currentData()
        if new:
            for other in self.cards.values():
                if other is not card and other.role.currentData() == new:
                    other.role.blockSignals(True)
                    other.role.setCurrentIndex(max(other.role.findData(card.previous_role or ""), 0))
                    other.role.blockSignals(False)
                    other.previous_role = other.role.currentData()
                    swapped = other.previous_role or tr('not used')
                    short = lambda d: d.replace("\\", "/").rsplit("/", 1)[-1]  # noqa: E731
                    self.status.setText(tr('{0} is now {1}; {2} is now {3}. Press Save to keep this.', short(other.device), swapped, short(card.device), new))
        card.previous_role = new
        self._update_summary()

    def _remove_card(self, card: CameraCard) -> None:
        self.cards.pop(card.device, None)
        card.setParent(None)
        self._relayout()
        self._restart_preview()
        self._update_summary()

    def _relayout(self) -> None:
        for i, card in enumerate(self.cards.values()):
            self.grid.addWidget(card, i // 2, i % 2)

    def assignment(self) -> dict[str, str]:
        out = {role: "" for role in ROLES}
        for dev, card in self.cards.items():
            role = card.role.currentData()
            if role:
                if out[role]:
                    out[role] += "," + dev  # duplicate role: reported by validation
                else:
                    out[role] = dev
        return out

    def _update_summary(self) -> None:
        parts = []
        for role in ROLES:
            devs = [c.device for c in self.cards.values() if c.role.currentData() == role]
            text = ", ".join(d.replace("\\", "/").rsplit("/", 1)[-1] for d in devs) if devs else "—"
            warn = tr('  ⚠ more than one camera') if len(devs) > 1 else ""
            parts.append(f"<b>{tr(role.capitalize())}</b>: {text}{warn}")
        self.summary.setText("&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts))

    # --------------------------------------------------------------- actions

    def _detect(self) -> None:
        self._stop_preview()
        self.detect_btn.setEnabled(False)
        self.status.setText(tr('Looking for USB cameras…'))
        self.detector = DetectWorker()
        self.detector.found.connect(self._on_detected)
        self.detector.start()

    def _on_detected(self, cameras) -> None:
        self.detect_btn.setEnabled(True)
        for info in cameras:
            self._add_card(info.device)
            if info.snapshot is not None:
                self.cards[info.device].show_image(info.snapshot)
        self.status.setText(
            tr('Found {0} USB camera(s).', len(cameras)) if cameras else tr('No USB cameras found. Check the cables, or add a stream URL.')
        )
        self._update_summary()
        self._start_preview()

    def _add_url(self) -> None:
        dev = self.url.text().strip()
        if dev:
            self._add_card(dev)
            self.url.clear()
            self._restart_preview()
            self._update_summary()

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('Video to use as a camera'), "", "Video (*.mp4 *.avi *.mov *.mkv)")
        if path:
            self.url.setText(path)
            self._add_url()

    def _save(self) -> None:
        assignment = self.assignment()
        problems = [p for p in validate_roles(assignment) if "No camera" not in p]
        problems += [tr('{0} has more than one camera', tr(role.capitalize())) for role, dev in assignment.items() if "," in dev]
        if problems:
            QMessageBox.warning(self, tr('Camera roles'), "\n".join(problems))
            return
        s = self.settings
        s.cameras = assignment
        s.camera_rotation = {}
        s.camera_mirror = {}
        for card in self.cards.values():
            role = card.role.currentData()
            if role:
                s.camera_rotation[role] = int(card.rotation.currentData())
                s.camera_mirror[role] = card.mirror.isChecked()
        s.save()
        used = [f"{r} = {d.replace(chr(92), '/').rsplit('/', 1)[-1]}" for r, d in assignment.items() if d]
        self.status.setText(tr('Saved: ') + (", ".join(used) if used else tr('no cameras assigned')))
        self.saved.emit()

    # --------------------------------------------------------------- preview

    def _start_preview(self) -> None:
        if self.preview is not None or not self.cards or not self.isVisible():
            return
        self.preview = PreviewWorker(list(self.cards))
        self.preview.frame.connect(self._on_frame)
        self.preview.failed.connect(lambda dev: self.cards[dev].tile.clear_frame(tr('Cannot open this camera')) if dev in self.cards else None)
        self.preview.start()

    def _stop_preview(self) -> None:
        if self.preview is not None:
            self.preview.stop()
            self.preview.wait(2000)
            retire(self.preview)  # several cameras can take longer than 2 s to release
            self.preview = None

    def _restart_preview(self) -> None:
        self._stop_preview()
        self._start_preview()

    def _on_frame(self, device: str, image) -> None:
        card = self.cards.get(device)
        if card is not None:
            card.show_image(image)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._start_preview()

    def hideEvent(self, event) -> None:  # noqa: N802
        # release the cameras so evaluation can open them
        self._stop_preview()
        super().hideEvent(event)

    def shutdown(self) -> None:
        self._stop_preview()
        if self.detector is not None:
            self.detector.wait(5000)
