"""Settings page: organised in tabs, with live system information and data tools."""

from __future__ import annotations

from backend.i18n import language, t as tr
import os
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from backend.drill.march import PACE_RATES
from backend.coach.local_model import is_local
from backend.store.db import snapshot
from desktop.settings import PROJECT_DIR, Settings, data_dir

RESOLUTIONS = ("1280x720", "1920x1080", "640x480")
DEFAULT_RECORDINGS = PROJECT_DIR / "data" / "footage" / "Recordings"


def system_info() -> list[tuple[str, str]]:
    """What the evaluation PC is running on, for the System tab."""
    rows: list[tuple[str, str]] = []
    try:
        import torch

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            rows.append(("GPU", f"{props.name} ({props.total_memory / 2**30:.0f} GB)"))
            rows.append(("CUDA (PyTorch)", f"{torch.version.cuda}, cuDNN {torch.backends.cudnn.version()}"))
        else:
            rows.append(("GPU", tr('none found: running on the CPU (much slower)')))
        rows.append(("PyTorch", torch.__version__))
    except Exception as exc:  # pragma: no cover
        rows.append(("PyTorch", tr('unavailable ({0})', exc)))
    try:
        import onnxruntime as ort

        gpu = "CUDAExecutionProvider" in ort.get_available_providers()
        rows.append(("ONNX Runtime (RTMPose)", f"{ort.__version__}, {('GPU' if gpu else tr('CPU only'))}"))
    except Exception:  # pragma: no cover
        rows.append(("ONNX Runtime (RTMPose)", tr('not installed')))
    try:
        import PySide6

        rows.append(("Qt (PySide6)", PySide6.__version__))
    except Exception:  # pragma: no cover
        pass
    usage = shutil.disk_usage(PROJECT_DIR)
    rows.append((tr('Free disk space'), tr('{0:.0f} GB of {1:.0f} GB', usage.free / 1000000000.0, usage.total / 1000000000.0)))
    return rows


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self._loading = False
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Settings'))
        title.setObjectName("PageTitle")
        root.addWidget(title)

        self.tabs = QTabWidget()
        self.tabs.setMaximumWidth(1000)
        self.tabs.addTab(self._general_tab(), tr('General'))
        self.tabs.addTab(self._evaluation_tab(), tr('Evaluation'))
        self.tabs.addTab(self._model_tab(), tr('Pose model'))
        self.tabs.addTab(self._recording_tab(), tr('Recording && photos'))
        self.tabs.addTab(self._coach_tab(), tr('AI coach'))
        self.tabs.addTab(self._data_tab(), tr('Data && system'))
        root.addWidget(self.tabs, 1)

        bar = QHBoxLayout()
        self.save_btn = QPushButton(tr('Save settings'))
        self.save_btn.setObjectName("Primary")
        self.save_btn.setShortcut("Ctrl+S")
        self.save_btn.clicked.connect(self._save)
        self.revert_btn = QPushButton(tr('Undo changes'))
        self.revert_btn.clicked.connect(self._load_values)
        defaults = QPushButton(tr('Restore defaults'))
        defaults.setToolTip(tr('Resets evaluation, model and recording settings. Cameras, instructor and unit are kept.'))
        defaults.clicked.connect(self._defaults)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        bar.addWidget(self.save_btn)
        bar.addWidget(self.revert_btn)
        bar.addWidget(defaults)
        bar.addWidget(self.status, 1)
        root.addLayout(bar)

        self._load_values()
        for w in self.findChildren(QLineEdit) + self.findChildren(QComboBox):
            (w.textChanged if isinstance(w, QLineEdit) else w.currentIndexChanged).connect(self._changed)
        for w in self.findChildren(QDoubleSpinBox) + self.findChildren(QSpinBox):
            w.valueChanged.connect(self._changed)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._changed)
        self._set_dirty(False)

    # ------------------------------------------------------------------ tabs
    @staticmethod
    def _page() -> tuple[QWidget, QFormLayout]:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        return page, form

    @staticmethod
    def _hint(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        return label

    def _general_tab(self) -> QWidget:
        page, form = self._page()
        self.coach_language = QComboBox()  # the language of the whole app and of the coaching
        for name, shown in (("English", "English"), ("Hindi", "हिन्दी (Hindi)"), ("Hinglish", "Hinglish")):
            self.coach_language.addItem(shown, name)
        form.addRow(tr('Language'), self.coach_language)
        self.ask_language = QCheckBox(tr('Ask for the language every time the app starts'))
        form.addRow("", self.ask_language)
        form.addRow("", self._hint(tr('The whole app switches to this language when you save. The AI model phrases English; Hindi and Hinglish use the instructor-written drill cues.')))
        self.instructor = QLineEdit()
        self.instructor.setPlaceholderText(tr('e.g. Sub Maj R. Singh'))
        self.unit = QLineEdit()
        self.unit.setPlaceholderText(tr('e.g. 1 Coy, MCEME'))
        form.addRow(tr('Instructor'), self.instructor)
        form.addRow(tr('Unit'), self.unit)
        form.addRow(self._hint(tr('Printed on every PDF report and saved with each evaluation.')))
        org = QLabel(tr('Simulation Development Division (SDD), MCEME'))
        org.setStyleSheet("font-weight: 600;")
        form.addRow(tr('Organisation'), org)
        return page

    def _evaluation_tab(self) -> QWidget:
        page, form = self._page()
        self.pass_mark = QSpinBox()
        self.pass_mark.setRange(50, 100)
        self.pass_mark.setSuffix(" / 100")
        form.addRow(tr('Pass mark'), self.pass_mark)
        form.addRow(self._hint(tr('A cadet passes with at least this overall score and no failed check. Default 80.')))
        self.height = QDoubleSpinBox()
        self.height.setRange(120, 220)
        self.height.setDecimals(0)
        self.height.setSuffix(" cm")
        form.addRow(tr('Default cadet height'), self.height)
        form.addRow(self._hint(tr('Used when a cadet has no height on the roster; height sets the scale of every cm measurement.')))
        self.pace = QComboBox()
        for label, rate in PACE_RATES.items():
            self.pace.addItem(label, rate)
        form.addRow(tr('Quick-march standard'), self.pace)
        return page

    def _model_tab(self) -> QWidget:
        page, form = self._page()
        self.model = QComboBox()
        self.model.addItem(tr('Automatic (RTMPose with feet, else YOLO11)'), "auto")
        self.model.addItem(tr('RTMPose body + feet (heels and toes)'), "rtmpose")
        self.model.addItem(tr('YOLO11 pose (17 points, no heels/toes)'), "yolo")
        form.addRow(tr('Model'), self.model)
        self.rtm_mode = QComboBox()
        self.rtm_mode.addItem(tr('Balanced (recommended)'), "balanced")
        self.rtm_mode.addItem(tr('Most accurate (slower)'), "performance")
        self.rtm_mode.addItem(tr('Fastest (less accurate)'), "lightweight")
        form.addRow(tr('RTMPose accuracy'), self.rtm_mode)
        form.addRow(self._hint(tr("Heel and toe points need RTMPose. 'Most accurate' downloads a larger model once and is still real-time on the RTX GPU.")))
        self.weights = QComboBox()
        self.weights.setEditable(True)
        self.weights.addItems(["yolo11m-pose.pt", "yolo11l-pose.pt", "yolo11x-pose.pt", "yolo11s-pose.pt", "yolo11n-pose.pt"])
        form.addRow(tr('YOLO weights'), self.weights)
        self.device = QComboBox()
        for label, value in ((tr('Automatic (GPU when available)'), "auto"), (tr('NVIDIA GPU (CUDA)'), "cuda"), ("CPU", "cpu")):
            self.device.addItem(label, value)
        form.addRow(tr('Run on'), self.device)
        return page

    def _recording_tab(self) -> QWidget:
        page, form = self._page()
        self.rec_dir = QLineEdit()
        self.rec_dir.setPlaceholderText(str(DEFAULT_RECORDINGS))
        browse = QPushButton(tr('Browse…'))
        browse.clicked.connect(self._browse_recordings)
        row = QHBoxLayout()
        row.addWidget(self.rec_dir, 1)
        row.addWidget(browse)
        form.addRow(tr('Recordings folder'), row)
        self.rec_res = QComboBox()
        self.rec_res.addItems(RESOLUTIONS)
        form.addRow(tr('Resolution'), self.rec_res)
        self.rec_fps = QSpinBox()
        self.rec_fps.setRange(10, 60)
        self.rec_fps.setSuffix(" fps")
        form.addRow(tr('Frame rate'), self.rec_fps)
        form.addRow(self._hint(tr('1280×720 at 30 fps is about 1 GB per camera per 10 minutes. Higher resolution helps the model see feet and hands in squad shots.')))
        self.lock_focus = QCheckBox(tr('Lock camera focus (autofocus off)'))
        self.focus_value = QSpinBox()
        self.focus_value.setRange(0, 255)
        self.focus_value.setSingleStep(5)
        focus_row = QHBoxLayout()
        focus_row.addWidget(self.lock_focus)
        focus_row.addWidget(QLabel(tr('Focus')))
        focus_row.addWidget(self.focus_value)
        focus_row.addStretch(1)
        self.lock_focus.toggled.connect(self.focus_value.setEnabled)
        form.addRow(tr('Camera focus'), focus_row)
        form.addRow(self._hint(tr('Autofocus refocuses when the cadet moves, blurring the feet for a moment. With focus locked, 0 is the far end, right for a cadet 3–5 m away; raise it in steps of 5 if the cadet looks blurry. Changes apply the next time the cameras start. Calibrate after changing it.')))
        self.require_photos = QCheckBox(tr('Require the front and side photos to register a cadet'))
        form.addRow(tr('Cadet photos'), self.require_photos)
        return page

    def _coach_tab(self) -> QWidget:
        page, form = self._page()
        form.addRow(self._hint(
            tr("After every evaluation the coach lists the corrections that lead to a perfect position, most important first, from the précis-based drill cues. With the AI coach on, a language model running on this PC (Ollama, GPU) rewrites them as an instructor's briefing. It only sees the measured facts, never changes a score, and an answer that invents numbers is rejected. Nothing leaves this PC.")
        ))  # fmt: skip
        self.coach_ai = QCheckBox(tr('Use the local AI model to phrase the coaching'))
        form.addRow(tr('AI coach'), self.coach_ai)
        self.coach_model = QComboBox()
        self.coach_model.setEditable(True)
        for name, label in (
            ("qwen2.5:7b", "Qwen 2.5 7B (recommended, 4.7 GB)"),
            ("llama3.1:8b", "Llama 3.1 8B (4.9 GB)"),
            ("qwen2.5:3b", "Qwen 2.5 3B (fast, 1.9 GB)"),
        ):  # fmt: skip
            self.coach_model.addItem(name)
            self.coach_model.setItemData(self.coach_model.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        form.addRow(tr('Model'), self.coach_model)
        self.coach_url = QLineEdit()
        form.addRow(tr('Ollama address'), self.coach_url)
        test = QPushButton(tr('Test AI coach'))
        test.setMaximumWidth(160)
        test.clicked.connect(self._test_coach)
        self.coach_status = QLabel("")
        self.coach_status.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(test)
        row.addWidget(self.coach_status, 1)
        form.addRow("", row)
        form.addRow(self._hint(tr('Set up once with start_ai_coach.ps1 (installs Ollama and downloads the model).')))
        return page

    def _test_coach(self) -> None:
        from backend.coach import LocalModel

        from PySide6.QtCore import QThread

        from desktop.threads import retire

        class Probe(QThread):  # starting Ollama can take ~20 s: keep the window responsive
            result = Signal(bool, str)

            def __init__(self, model) -> None:
                super().__init__()
                self.model = model

            def run(self) -> None:
                self.model.ensure_running()
                self.result.emit(*self.model.status())

        def show(ok: bool, message: str) -> None:
            self.coach_status.setText(("✓ " if ok else "✗ ") + message)
            self.coach_status.setStyleSheet(f"color: {'#2e7d32' if ok else '#b00020'}; font-weight: 600;")

        retire(getattr(self, "_coach_probe", None))
        self.coach_status.setText(tr('Starting the AI coach…'))
        self.coach_status.setStyleSheet("")
        self._coach_probe = Probe(LocalModel(self.coach_model.currentText().strip(), self.coach_url.text().strip()))
        self._coach_probe.result.connect(show)
        self._coach_probe.start()

    def _promote(self):
        from PySide6.QtWidgets import QInputDialog
        from backend.ml.registry import MODELS, promote, active
        versions = sorted((p.parent.name for p in MODELS.glob("*/manifest.json")), reverse=True)
        if versions:
            version, ok = QInputDialog.getItem(self, tr("Activate model"), tr("Active model") + " · " +
                                               (active() or "—"), versions, 0, False)
            if not ok:
                return
            try:
                if promote(version):
                    QMessageBox.information(self, tr("Active model"), version)
                    return
            except (OSError, KeyError, ValueError, TypeError):
                pass
        QMessageBox.warning(self, tr("Activate model"), tr("No eligible improvement. Keep collecting labelled takes."))

    def _data_tab(self) -> QWidget:
        page, form = self._page()
        folder = QLabel(str(data_dir()))
        folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        open_btn = QPushButton(tr('Open'))
        open_btn.clicked.connect(lambda: os.startfile(str(data_dir())))
        row = QHBoxLayout()
        row.addWidget(folder, 1)
        row.addWidget(open_btn)
        form.addRow(tr('Data folder'), row)

        backup = QPushButton(tr('Back up data…'))
        backup.setToolTip(tr('Database, cadet photos, calibration and settings in one .zip (pose cache and models are skipped).'))
        backup.clicked.connect(self._backup)
        tools = QHBoxLayout()
        tools.addWidget(backup)
        tools.addStretch(1)
        form.addRow(tr('Data tools'), tools)

        activate = QPushButton(tr("Choose trained model…"))
        activate.clicked.connect(self._promote)
        form.addRow("", activate)
        self.info_form = QFormLayout()
        info_box = QWidget()
        info_box.setLayout(self.info_form)
        form.addRow(QLabel(f"<b>{tr('System')}</b>"))
        form.addRow(info_box)
        refresh = QPushButton(tr('Refresh'))
        refresh.clicked.connect(self._refresh_system)
        refresh.setMaximumWidth(140)
        form.addRow("", refresh)
        self._refresh_system()
        return page

    # ------------------------------------------------------------------ values
    def _load_values(self) -> None:
        s = self.settings
        self._loading = True
        self.instructor.setText(s.instructor)
        self.unit.setText(s.unit)
        self.pass_mark.setValue(int(round(s.pass_mark)))
        self.height.setValue(s.default_height_cm)
        self.pace.setCurrentIndex(max(self.pace.findData(int(s.paces_per_min)), 0))
        self.model.setCurrentIndex(max(self.model.findData(s.pose_model), 0))
        self.rtm_mode.setCurrentIndex(max(self.rtm_mode.findData(s.rtm_mode), 0))
        self.weights.setCurrentText(s.yolo_weights)
        self.device.setCurrentIndex(max(self.device.findData(s.device), 0))
        self.rec_dir.setText(s.recordings_dir)
        self.rec_res.setCurrentText(s.record_resolution)
        self.rec_fps.setValue(int(s.record_fps))
        self.lock_focus.setChecked(bool(s.lock_focus))
        self.focus_value.setValue(int(s.focus_value))
        self.focus_value.setEnabled(bool(s.lock_focus))
        self.require_photos.setChecked(bool(s.require_all_photos))
        self.ask_language.setChecked(bool(s.ask_language))
        self.coach_ai.setChecked(bool(s.coach_ai))
        self.coach_model.setCurrentText(s.coach_model)
        self.coach_language.setCurrentIndex(max(self.coach_language.findData(s.coach_language), 0))
        self.coach_url.setText(s.coach_url)
        self._loading = False
        self._set_dirty(False)

    def _changed(self, *_args) -> None:
        if not self._loading:
            self._set_dirty(True)

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        self.save_btn.setEnabled(dirty)
        self.revert_btn.setEnabled(dirty)
        if dirty:
            self.status.setText(tr('● Unsaved changes'))
            self.status.setStyleSheet("color: #b36b00; font-weight: 600;")

    def _save(self) -> None:
        if self.device.currentData() == "cuda" and not any(k == "GPU" and "none" not in v for k, v in system_info()):
            QMessageBox.warning(self, tr('No GPU'), tr("No NVIDIA GPU is available, so 'NVIDIA GPU' cannot be used. Choose Automatic or CPU."))
            return
        rec_dir = self.rec_dir.text().strip()
        if rec_dir and not Path(rec_dir).is_absolute():
            QMessageBox.warning(self, tr('Recordings folder'), tr('Give the full path of the recordings folder (or leave it empty).'))
            return
        url = self.coach_url.text().strip()
        if url and not is_local(url):
            QMessageBox.warning(self, tr('AI coach address'), tr('Use an address on this PC (127.0.0.1 or localhost), so nothing leaves the computer.'))
            return
        s = self.settings
        model_before = (s.pose_model, s.rtm_mode, s.yolo_weights, s.device)
        s.instructor = self.instructor.text().strip()
        s.unit = self.unit.text().strip()
        s.pass_mark = float(self.pass_mark.value())
        s.default_height_cm = self.height.value()
        s.paces_per_min = float(self.pace.currentData())
        s.pose_model = self.model.currentData()
        s.rtm_mode = self.rtm_mode.currentData()
        s.yolo_weights = self.weights.currentText().strip() or "yolo11m-pose.pt"
        s.device = self.device.currentData()
        s.recordings_dir = rec_dir
        s.record_resolution = self.rec_res.currentText()
        s.record_fps = int(self.rec_fps.value())
        s.lock_focus = self.lock_focus.isChecked()
        s.focus_value = int(self.focus_value.value()) // 5 * 5
        s.require_all_photos = self.require_photos.isChecked()
        s.ask_language = self.ask_language.isChecked()
        s.coach_ai = self.coach_ai.isChecked()
        s.coach_model = self.coach_model.currentText().strip() or Settings().coach_model
        s.coach_language = self.coach_language.currentData()
        s.coach_url = self.coach_url.text().strip() or Settings().coach_url
        try:
            s.save()
        except OSError as exc:
            QMessageBox.critical(self, tr('Settings'), tr('Could not save the settings:\n{0}', exc))
            return
        self._set_dirty(False)
        changed_model = model_before != (s.pose_model, s.rtm_mode, s.yolo_weights, s.device)
        note = tr(' The pose model is reloading in the background.') if changed_model else ""
        self.status.setText(tr('✓ Saved {0:%H:%M}.{1}', datetime.now(), note))
        self.status.setStyleSheet("color: #2e7d32; font-weight: 600;")
        self.saved.emit()

    def _defaults(self) -> None:
        if QMessageBox.question(
            self, "Restore defaults",
            "Reset evaluation, pose model and recording settings to their defaults?\n"
            "Cameras, instructor and unit are kept. Nothing changes until you press Save.",
        ) != QMessageBox.StandardButton.Yes:  # fmt: skip
            return
        fresh = Settings()
        self._loading = True
        self.pass_mark.setValue(int(fresh.pass_mark))
        self.height.setValue(fresh.default_height_cm)
        self.pace.setCurrentIndex(max(self.pace.findData(int(fresh.paces_per_min)), 0))
        self.model.setCurrentIndex(max(self.model.findData(fresh.pose_model), 0))
        self.rtm_mode.setCurrentIndex(max(self.rtm_mode.findData(fresh.rtm_mode), 0))
        self.weights.setCurrentText(fresh.yolo_weights)
        self.device.setCurrentIndex(max(self.device.findData(fresh.device), 0))
        self.rec_dir.setText(fresh.recordings_dir)
        self.rec_res.setCurrentText(fresh.record_resolution)
        self.rec_fps.setValue(fresh.record_fps)
        self.lock_focus.setChecked(fresh.lock_focus)
        self.focus_value.setValue(fresh.focus_value)
        self.require_photos.setChecked(fresh.require_all_photos)
        self.coach_ai.setChecked(fresh.coach_ai)
        self.coach_model.setCurrentText(fresh.coach_model)
        pass  # the language is kept, like the instructor and unit
        self.coach_url.setText(fresh.coach_url)
        self._loading = False
        self._set_dirty(True)

    # ------------------------------------------------------------------ tools
    def _browse_recordings(self) -> None:
        start = self.rec_dir.text().strip() or str(DEFAULT_RECORDINGS)
        path = QFileDialog.getExistingDirectory(self, tr('Folder for recordings'), start)
        if path:
            self.rec_dir.setText(str(Path(path)))

    def _refresh_system(self) -> None:
        while self.info_form.rowCount():
            self.info_form.removeRow(0)
        for key, value in system_info():
            label = QLabel(value)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.info_form.addRow(f"{key}:", label)

    def _backup(self) -> None:
        name = f"DrillEval-backup-{datetime.now():%Y%m%d-%H%M}.zip"
        path, _ = QFileDialog.getSaveFileName(self, tr('Back up data'), str(Path.home() / "Documents" / name), "Zip (*.zip)")
        if not path:
            return
        base = data_dir()
        skip = {"cache", "models", "pose_cache"}
        count = 0
        try:
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in base.rglob("*"):
                    rel = f.relative_to(base)
                    if f.is_file() and rel.parts[0] not in skip and not f.name.startswith("drill.db"):
                        zf.write(f, rel)
                        count += 1
                db = base / "drill.db"
                if db.exists():  # a consistent copy: the live file may be mid-write
                    with tempfile.TemporaryDirectory() as tmp:
                        copy = Path(tmp) / "drill.db"
                        snapshot(db, copy)
                        zf.write(copy, "drill.db")
                        count += 1
        except OSError as exc:
            QMessageBox.critical(self, tr('Backup'), tr('Backup failed:\n{0}', exc))
            return
        QMessageBox.information(self, tr('Backup'), tr('Saved {0} file(s) to\n{1}', count, path))

