"""Record page: record all connected cameras at once to build the drill dataset."""

from __future__ import annotations

from backend.i18n import t as tr
import os
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from backend.media.recorder import MultiCamRecorder, TakeInfo, safe_name
from backend.store.db import Store
from desktop.threads import retire
from desktop.settings import PROJECT_DIR, Settings
from desktop.widgets import CameraGrid, CameraTile

from backend.ml.dataset import DRILLS, VIEWS
from desktop.labels import Labels, inventory
RESOLUTIONS = ("1280x720", "1920x1080", "640x480")
DEFAULT_ROOT = PROJECT_DIR / "data" / "footage" / "Recordings"


class _Opener(QThread):
    """Opens the cameras off the UI thread (DirectShow takes about a second each)."""

    done = Signal(object)

    def __init__(self, settings: Settings, width: int, height: int) -> None:
        super().__init__()
        self.settings, self.width, self.height = settings, width, height

    def run(self) -> None:
        s = self.settings
        rec = MultiCamRecorder(
            {r: s.cameras.get(r, "") for r in VIEWS}, rotation=s.camera_rotation, mirror=s.camera_mirror,
            width=self.width, height=self.height,
        )  # fmt: skip
        self.done.emit(rec)


class _Closer(QThread):
    def __init__(self, recorder):
        super().__init__()
        self.recorder = recorder

    def run(self):
        try:
            self.recorder.close()
        except OSError:
            import logging
            logging.exception("Recording incomplete during shutdown")


class RecordPage(QWidget):
    recorded = Signal(str)  # take folder

    def __init__(self, store: Store, settings: Settings) -> None:
        super().__init__()
        self.store = store
        self.settings = settings
        self.recorder: MultiCamRecorder | None = None
        self.opener: _Opener | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Record footage'))
        title.setObjectName("PageTitle")
        root.addWidget(title)
        hint = QLabel(
            tr('Records every camera assigned on the Cameras page at the same time, in sync, into a dataset folder (Dataset\\<Drill>\\take_N\\front.mp4, side.mp4 + take.json). Existing takes are never overwritten.')
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        form = QFormLayout()
        self.drill = QComboBox()
        self.drill.setEditable(False)
        self.drill.addItems(DRILLS)
        self.cadet = QComboBox()
        self.notes = QLineEdit()
        self.notes.setPlaceholderText(tr('optional: weather, ground, anything useful for training'))
        self.folder = QLineEdit(settings.recordings_dir or str(DEFAULT_ROOT))
        browse = QPushButton(tr('Browse…'))
        browse.clicked.connect(self._browse)
        open_btn = QPushButton(tr('Open folder'))
        open_btn.clicked.connect(lambda: self._open(Path(self.folder.text())))
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(browse)
        frow.addWidget(open_btn)
        self.resolution = QComboBox()
        self.resolution.addItems(RESOLUTIONS)
        self.resolution.setCurrentText(settings.record_resolution)
        self.fps = QSpinBox()
        self.fps.setRange(10, 60)
        self.fps.setValue(int(settings.record_fps))
        self.fps.setSuffix(" fps")
        qrow = QHBoxLayout()
        qrow.addWidget(self.resolution)
        qrow.addWidget(self.fps)
        qrow.addStretch(1)
        form.addRow(tr('Drill'), self.drill)
        form.addRow(tr('Cadet'), self.cadet)
        self.labels = Labels()
        form.addRow(tr("Training label"), self.labels)
        self.extra_views = [QLineEdit(), QLineEdit()]
        for widget, role in zip(self.extra_views, ("back", "corner")):
            widget.setPlaceholderText(tr(role))
        for widget in self.extra_views:
            qrow.addWidget(widget)
        dataset = QPushButton(tr("Dataset"))
        dataset.setShortcut("Ctrl+D")
        dataset.clicked.connect(lambda: inventory(self, Path(self.folder.text() or DEFAULT_ROOT)))
        qrow.addWidget(dataset)
        form.addRow(tr('Notes'), self.notes)
        form.addRow(tr('Save to'), frow)
        form.addRow(tr('Quality'), qrow)
        root.addLayout(form)

        bar = QHBoxLayout()
        self.connect_btn = QPushButton(tr('Connect cameras'))
        self.connect_btn.clicked.connect(self._toggle_cameras)
        self.record_btn = QPushButton(tr('●  Start recording'))
        self.record_btn.setObjectName("Danger")
        self.record_btn.setMinimumHeight(48)
        self.record_btn.setShortcut("F9")
        self.record_btn.setToolTip("F9")
        self.connect_btn.setMinimumHeight(48)
        self.record_btn.setEnabled(False)
        self.record_btn.clicked.connect(self._toggle_recording)
        self.status = QLabel(tr("Press Connect cameras to check the picture."))
        self.status.setWordWrap(True)
        self.status.setObjectName("Muted")
        bar.addWidget(self.connect_btn)
        bar.addWidget(self.record_btn)
        bar.addWidget(self.status, 1)
        root.addLayout(bar)

        self.tiles: dict[str, CameraTile] = {}
        self.tile_info: dict[str, QLabel] = {}
        captions = QHBoxLayout()
        for role in VIEWS:
            self.tiles[role] = CameraTile(role)
            info = QLabel(f"{tr(role.capitalize())}: {settings.cameras.get(role) or tr('not assigned')}")
            info.setObjectName("Muted")
            info.setAlignment(Qt.AlignmentFlag.AlignCenter)
            captions.addWidget(info, 1)
            self.tile_info[role] = info
        root.addWidget(CameraGrid(list(self.tiles.values())), 1)
        root.addLayout(captions)

        self.timer = QTimer(self)
        self.timer.setInterval(66)
        self.timer.timeout.connect(self._tick)
        self.refresh_cadets()

    # ------------------------------------------------------------------ helpers
    def refresh_cadets(self) -> None:
        current = self.cadet.currentData()
        self.cadet.clear()
        self.cadet.addItem(tr('— none —'), None)
        for c in self.store.cadets():
            self.cadet.addItem(f"{c.name}" + (f"  ({c.number})" if c.number else ""), c.id)
        i = self.cadet.findData(current)
        self.cadet.setCurrentIndex(max(i, 0))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr('Folder for recordings'), self.folder.text())
        if path:
            self.folder.setText(path)
            self.settings.recordings_dir = path
            self.settings.save()

    @staticmethod
    def _open(path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(str(path))  # Windows Explorer

    # ------------------------------------------------------------------ cameras
    def _toggle_cameras(self) -> None:
        if self.recorder is not None:
            if self.recorder.recording:
                return
            self.close_cameras()
            return
        if not any(d.strip() for d in self.settings.cameras.values()) and not any(w.text().strip() for w in self.extra_views):
            QMessageBox.warning(self, tr('No cameras'), tr('Assign cameras to front / side on the Cameras page first.'))
            return
        w, h = (int(x) for x in self.resolution.currentText().split("x"))
        self.connect_btn.setEnabled(False)
        self.status.setText(tr('Connecting cameras…'))
        for role, tile in self.tiles.items():
            tile.clear_frame("connecting…" if self.settings.cameras.get(role, "").strip() else tr('not assigned'))
        from dataclasses import replace
        devices = dict(self.settings.cameras, back=self.extra_views[0].text(), corner=self.extra_views[1].text())
        self.opener = _Opener(replace(self.settings, cameras=devices), w, h)
        self.opener.done.connect(self._opened)
        self.opener.start()

    def _opened(self, rec: MultiCamRecorder) -> None:
        retire(self.opener)  # done is emitted from inside run(): the thread is still ending
        self.opener = None
        self.connect_btn.setEnabled(True)
        if not self.isVisible():  # left the page while connecting: do not hold the cameras
            self._release(rec)
            self.status.setText(tr('Cameras not connected.'))
            return
        if not rec.threads:
            self._release(rec)
            msg = "\n".join(f"{r}: {e}" for r, e in rec.failed.items()) or tr('No camera answered.')
            QMessageBox.warning(self, tr('Cameras'), tr('No camera could be opened.\n\n{0}\n\nA camera can be used by only one program or page at a time: stop live mode on the Evaluate page, leave the Cameras page, close other apps using the cameras (Teams, Zoom, Camera app), then try again.', msg))
            self.status.setText(tr('Cameras not connected.'))
            return
        self.recorder = rec
        self.connect_btn.setText(tr('Disconnect cameras'))
        self.record_btn.setEnabled(True)
        for role, err in rec.failed.items():
            self.tiles[role].clear_frame(f"{role}: {err}")
        self.timer.start()
        problems = tr('  ·  not working: {0}', ', '.join(rec.failed)) if rec.failed else ""
        self.status.setText(tr('{0} camera(s) ready{1}.', len(rec.threads), problems))

    def _release(self, rec):
        if not isinstance(rec, MultiCamRecorder):
            rec.close()
            return
        self.connect_btn.setEnabled(False)
        closer = _Closer(rec)
        closer.finished.connect(self._released)
        closer.start()
        retire(closer)

    def _released(self):
        self.connect_btn.setEnabled(True)

    def close_cameras(self) -> None:
        self.timer.stop()
        if self.recorder is not None:
            self._release(self.recorder)
            self.recorder = None
        self.connect_btn.setText(tr('Connect cameras'))
        self.labels.setEnabled(True)
        self.record_btn.setEnabled(False)
        self.record_btn.setText(tr('●  Start recording'))
        for tile in self.tiles.values():
            tile.clear_frame()
        self.status.setText(tr('Cameras not connected.'))

    # ------------------------------------------------------------------ recording
    def _toggle_recording(self) -> None:
        rec = self.recorder
        if rec is None:
            return
        if rec.recording:
            self._stop()
            return
        drill = safe_name(self.drill.currentText())
        root = Path(self.folder.text().strip() or DEFAULT_ROOT)
        cadet = self.cadet.currentText() if self.cadet.currentData() is not None else ""
        info = TakeInfo(
            drill=drill, cadet=cadet, cadet_id=self.cadet.currentData(), instructor=self.settings.instructor,
            notes=self.notes.text().strip(),
        )  # fmt: skip
        try:
            info.extra = self.labels.read()
            if info.extra["performer"]:
                info.cadet, info.cadet_id, info.instructor = "", None, ""
            folder = rec.start(root, info, fps=self.fps.value())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, tr('Cannot record'), str(exc))
            return
        self.labels.setEnabled(False)
        self.record_btn.setText(tr('■  Stop recording'))
        self.connect_btn.setEnabled(False)
        self.status.setText(tr('● REC  {0}', folder))

    def _stop(self) -> None:
        rec = self.recorder
        self.labels.setEnabled(True)
        duration = rec.elapsed()
        stats = rec.stats()
        try:
            folder = rec.stop()
        except OSError:
            self.record_btn.setText(tr('●  Start recording'))
            self.connect_btn.setEnabled(True)
            self.status.setText(tr("Take incomplete. Check cables and free disk space, then record again."))
            return
        self.record_btn.setText(tr('●  Start recording'))
        self.connect_btn.setEnabled(True)
        if folder is None:
            self.status.setText(tr('Nothing was recorded.'))
            return
        # one line on the page instead of a pop-up, so the next take can start at once
        counts = "  ·  ".join(
            tr('{0}: {1} frames ({2:.0f} fps from the camera)', r, s.written, s.captured / duration) if duration else tr('{0}: {1} frames', r, s.written)
            for r, s in stats.items()
        )
        self.status.setText(tr('Saved {0} of {1} ({2:.0f} s).', folder.name, folder.parent.name, duration) + "  " + counts)
        self.labels.load(dict(self.labels.read(), label="unlabelled", faults=[]))
        self.recorded.emit(str(folder))

    def _tick(self) -> None:
        rec = self.recorder
        if rec is None:
            return
        for role, frame in rec.previews().items():
            if frame is not None:
                self.tiles[role].show_frame(frame)
        for role, s in rec.stats().items():
            state = f"  ·  {s.error}" if s.error else ""
            extra = tr('  ·  {0} frames', s.written) if rec.recording else ""
            self.tile_info[role].setText(tr('{0}: camera {1}, {2}×{3}{4}{5}', tr(role.capitalize()), s.device, s.width, s.height, extra, state))
        if rec.recording:
            t = int(rec.elapsed())
            self.status.setText(tr('● REC  {0:02d}:{1:02d}   →  {2}', t // 60, t % 60, rec.folder))

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        # leaving the page releases the cameras for live evaluation; a running recording carries on
        if not event.spontaneous() and self.recorder is not None and not self.recorder.recording:
            self.close_cameras()

    def shutdown(self) -> None:
        if self.opener is not None:  # cameras still connecting: wait, then release them
            self.opener.done.disconnect()
            self.opener.done.connect(lambda rec: rec.close(), Qt.ConnectionType.DirectConnection)
            retire(self.opener)
        self.close_cameras()
