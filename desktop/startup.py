"""Startup loading screen: services load in the background while a splash shows progress.

A failed service never blocks startup: it is reported as a warning and the app continues.
The splash has a timeout so it can never hang forever.
"""

from __future__ import annotations

from backend.i18n import t as tr
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QPropertyAnimation, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from desktop.settings import Settings
from desktop.threads import retire

LOGGER = logging.getLogger("drilleval")
ASSETS = Path(__file__).resolve().parent / "assets"
TIMEOUT_MS = 90_000  # the splash closes after this even if a service is still loading


@dataclass
class StartupResult:
    pose_name: str | None = None
    coach_ready: bool | None = None  # None: not requested
    warnings: list[str] = field(default_factory=list)


class StartupLoader(QThread):
    """Loads the pose model and the AI coach off the GUI thread."""

    progress = Signal(int, str)  # percent, status line
    warning = Signal(str)
    done = Signal(object)  # StartupResult

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.result = StartupResult()

    def _warn(self, text: str) -> None:
        self.result.warnings.append(text)
        self.warning.emit(text)

    def _load_coach(self) -> None:
        try:
            from backend.coach import LocalModel

            model = LocalModel(self.settings.coach_model, self.settings.coach_url)
            if model.ensure_running() and model.status()[0]:
                model.warm()
                self.result.coach_ready = True
            else:
                self.result.coach_ready = False
                self._warn(tr('AI coach is not set up: using drill cues'))
        except Exception as exc:  # noqa: BLE001 - the coach falls back to drill cues
            LOGGER.info("AI coach warm-up skipped", exc_info=True)
            self.result.coach_ready = False
            self._warn(tr('AI coach unavailable ({0}): using drill cues', type(exc).__name__))

    def _load_pose(self) -> None:
        try:
            import numpy as np

            from desktop.workers import get_estimator

            estimator = get_estimator(self.settings)
            estimator(np.zeros((480, 640, 3), dtype=np.uint8))
            self.result.pose_name = estimator.name
        except Exception as exc:  # noqa: BLE001 - the first evaluation will retry
            LOGGER.warning("Pose warm-up failed", exc_info=True)
            self._warn(tr('Pose model not loaded ({0}): it will load on first evaluation', type(exc).__name__))

    def run(self) -> None:
        try:
            coach = None
            if self.settings.coach_ai:
                self.progress.emit(10, tr('Starting AI coach…'))
                coach = threading.Thread(target=self._load_coach, daemon=True, name="coach-warm")
                coach.start()
            self.progress.emit(25, tr('Loading pose model on GPU…'))
            self._load_pose()
            self.progress.emit(70, tr('Pose model ready') if self.result.pose_name else tr('Pose model unavailable'))
            if coach is not None:
                self.progress.emit(75, tr('Waiting for AI coach…'))
                coach.join()
                self.progress.emit(95, tr('AI coach ready') if self.result.coach_ready else tr('AI coach unavailable'))
        except Exception as exc:  # noqa: BLE001 - never block startup
            LOGGER.exception("Startup loader failed")
            self._warn(tr('Startup error: {0}', exc))
        self.done.emit(self.result)


class LogoRing(QWidget):
    """The logo inside a smooth spinning arc; the arc grows as loading progresses."""

    def __init__(self, pix: QPixmap, size: int = 170) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.logo = QLabel(self)
        self.logo.setObjectName("SplashLogo")
        inner = size - 56
        self.logo.setPixmap(pix.scaled(inner, inner, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo.setGeometry(28, 28, inner, inner)
        self.angle = 0.0
        self.sweep = 70.0
        self.target = 70.0
        self.phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def set_percent(self, percent: int) -> None:
        self.target = 70.0 + 2.5 * max(0, min(100, percent))  # 70..320 degrees

    def _tick(self) -> None:
        self.angle = (self.angle + 5.0) % 360.0
        self.phase += 0.05
        self.sweep += (self.target - self.sweep) * 0.06  # ease toward the target
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(8, 8, self.width() - 16, self.height() - 16)
        track = QPen(QColor("#e3e8dc"), 6)
        p.setPen(track)
        p.drawEllipse(rect)
        pulse = 0.5 + 0.5 * math.sin(self.phase)
        arc = QPen(QColor(59, int(110 + 40 * pulse), 42), 6)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arc)
        p.drawArc(rect, int(-self.angle * 16), int(-self.sweep * 16))
        p.end()

    def stop(self) -> None:
        self._timer.stop()


class SplashScreen(QWidget):
    """Frameless loading window: logo, app name, progress bar, status line, warnings."""

    finished = Signal(object)  # StartupResult (possibly partial after a timeout)

    def __init__(self, timeout_ms: int = TIMEOUT_MS) -> None:
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("Splash")
        self.setFixedSize(480, 400)
        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(350)
        self.setStyleSheet("#Splash { background: #ffffff; border: 2px solid #3b5b2a; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 24, 32, 20)
        lay.setSpacing(8)
        pix = QPixmap(str(ASSETS / "sdd_logo.png"))
        if pix.isNull():
            pix = QPixmap(str(ASSETS / "logo.png"))
        self.ring = LogoRing(pix)
        lay.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel(tr("Drill Evaluation"))
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 22pt; font-weight: 600; color: #223;")
        lay.addWidget(title)
        sub = QLabel("SDD · MCEME")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("color: #667;")
        lay.addWidget(sub)
        lay.addStretch(1)
        self.status = QLabel(tr('Starting…'))
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.status)
        self.warnings = QLabel("")
        self.warnings.setWordWrap(True)
        self.warnings.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.warnings.setStyleSheet("color: #b36b00;")
        self.warnings.setMinimumHeight(40)
        lay.addWidget(self.warnings)

        self.loader: StartupLoader | None = None
        self._finished = False
        self._result: StartupResult | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timed_out)
        self._timeout_ms = timeout_ms

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()

    def dismiss(self) -> None:
        """Fade out, then close."""
        self.ring.stop()
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.close)
        self._fade.start()

    def set_progress(self, percent: int, text: str) -> None:
        self.ring.set_percent(percent)
        self.status.setText(text)
        QApplication.processEvents()

    def add_warning(self, text: str) -> None:
        LOGGER.warning("Startup: %s", text)
        self.warnings.setText("⚠ " + text if not self.warnings.text() else self.warnings.text() + "\n⚠ " + text)

    def start(self, settings: Settings) -> None:
        """Begin loading in the background; ``finished`` fires once (done, or on timeout)."""
        self.loader = StartupLoader(settings)
        self._result = self.loader.result
        self.loader.progress.connect(self.set_progress)
        self.loader.warning.connect(self.add_warning)
        self.loader.done.connect(self._done)
        self._timer.start(self._timeout_ms)
        self.loader.start()

    def _done(self, result) -> None:
        self._finish(result)

    def _timed_out(self) -> None:
        if self._result is not None:
            self._result.warnings.append("Startup timed out: remaining services keep loading")
        LOGGER.warning("Startup timed out")
        self._finish(self._result or StartupResult(warnings=[tr('Startup timed out')]))

    def _finish(self, result) -> None:
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        retire(self.loader)  # on timeout the loader may still be running: keep it alive
        self.finished.emit(result)
