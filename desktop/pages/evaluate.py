"""Evaluate page: choose the cadet and the drill, start the front and side cameras, see the result."""

from __future__ import annotations

from backend.i18n import t as tr
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from backend.coach import rule_coaching
from backend.drill.evaluator import PositionResult, compatible
from backend.drill.rules import POSITION_TITLES, Position
from backend.store.db import Store
from desktop import overlay
from desktop.phone import PhoneBridge, bones_of
from desktop.threads import retire
from desktop.report import build_html, write_pdf
from desktop.settings import Settings
from desktop.widgets import CameraGrid, CameraTile, CoachPanel, RuleTable, ScoreBadge, coaching_html, rule_rows
from desktop.workers import CoachWorker, LiveWorker

VIEWS = ("front", "side")


class EvaluatePage(QWidget):
    saved = Signal()  # a result was saved to a cadet's record
    call_command = Signal(object)  # Position to call through the speaker
    open_cameras = Signal()  # asked for when live is started with no camera set up

    def __init__(self, store: Store, settings: Settings) -> None:
        super().__init__()
        self.store = store
        self.settings = settings
        self.result: PositionResult | None = None
        self.live: LiveWorker | None = None
        self.phone: PhoneBridge | None = None  # the phone app's server, while switched on
        self.result_fresh = False
        self.result_from_phone = False
        self.phone_view: str | None = None  # "front" or "side" while the phone is the camera
        self.coaching = None
        self.coach_worker: CoachWorker | None = None
        self.last_frames: dict = {}
        self._build()
        for keys, action in (("Ctrl+E", lambda: self._toggle_live()), ("Ctrl+S", self._save), ("Ctrl+P", self._export_pdf)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)

    # ------------------------------------------------------------------ layout

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Evaluate'))
        title.setObjectName("PageTitle")
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch(1)
        self.phone_btn = QPushButton(tr('📱 Phone camera'))
        self.phone_btn.setCheckable(True)
        self.phone_btn.setToolTip(tr('Use an Android phone as one camera: it connects to this PC over Wi-Fi'))
        self.phone_btn.toggled.connect(self._phone_toggled)
        head.addWidget(self.phone_btn)
        root.addLayout(head)
        self.phone_label = QLabel("")
        self.phone_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.phone_label.setStyleSheet("font-weight: 700; font-size: 12pt;")
        self.phone_label.setVisible(False)
        root.addWidget(self.phone_label)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.cadet_box = QComboBox()
        self.cadet_box.setMinimumWidth(200)
        self.position_box = QComboBox()
        for p in Position:
            self.position_box.addItem(tr(POSITION_TITLES[p]), p)
        self.position_box.setMaxVisibleItems(len(Position))
        self.position_box.setMinimumWidth(300)
        self.position_box.currentIndexChanged.connect(self._position_changed)
        for w, label in ((self.cadet_box, tr('1. Cadet')), (self.position_box, tr('2. Drill'))):
            box = QVBoxLayout()
            cap = QLabel(label)
            cap.setObjectName("Muted")
            box.addWidget(cap)
            box.addWidget(w)
            bar.addLayout(box)
        self.run_btn = QPushButton(tr('Start live'))
        self.run_btn.setObjectName("Primary")
        self.run_btn.setMinimumWidth(160)
        self.run_btn.setToolTip("Ctrl+E")
        self.run_btn.clicked.connect(lambda: self._toggle_live())
        start_box = QVBoxLayout()
        cap = QLabel(tr('3. Start'))
        cap.setObjectName("Muted")
        start_box.addWidget(cap)
        start_box.addWidget(self.run_btn)
        bar.addLayout(start_box)
        self.call_btn = QPushButton(tr('🔊 Call command'))
        self.call_btn.setToolTip(tr('Say the drill through the speaker in Hindi, then evaluate it'))
        self.call_btn.clicked.connect(lambda: self.call_command.emit(self._position()))
        bar.addWidget(self.call_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        bar.addStretch(1)
        self.relock_btn = QPushButton(tr('Re-lock cadet'))
        self.relock_btn.setToolTip(tr('Forget the locked cadet; the next person in front of the cameras is learned'))
        self.relock_btn.clicked.connect(self.relock_target)
        self.relock_btn.setEnabled(False)
        bar.addWidget(self.relock_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        self.signal_box = QCheckBox(tr('Lock by hand signal'))
        self.signal_box.setToolTip(tr('Evaluate the person who raises one hand above the head, then the other'))
        self.signal_box.setChecked(self.settings.gesture_lock)
        self.signal_box.toggled.connect(self._signal_toggled)
        bar.addWidget(self.signal_box, alignment=Qt.AlignmentFlag.AlignBottom)
        root.addLayout(bar)

        self.progress_label = QLabel("")  # what the cameras are doing
        self.progress_label.setObjectName("Muted")
        root.addWidget(self.progress_label)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.tiles = {v: CameraTile(v) for v in VIEWS}
        left_layout.addWidget(CameraGrid(list(self.tiles.values())), 1)
        split.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        self.badge = ScoreBadge()
        right_layout.addWidget(self.badge)
        self.advice = QLabel()
        self.advice.setWordWrap(True)
        self.advice.setTextFormat(Qt.TextFormat.PlainText)
        right_layout.addWidget(self.advice)
        self.rules = RuleTable()
        right_layout.addWidget(self.rules, 3)
        self.coach = CoachPanel()
        self.coach.ask_btn.clicked.connect(lambda: self._ask_coach(auto=False))
        right_layout.addWidget(self.coach, 2)
        actions = QHBoxLayout()
        self.save_btn = QPushButton(tr('Save to cadet record'))
        self.save_btn.clicked.connect(self._save)
        self.pdf_btn = QPushButton(tr('Export PDF…'))
        self.pdf_btn.clicked.connect(self._export_pdf)
        actions.addWidget(self.save_btn)
        actions.addWidget(self.pdf_btn)
        right_layout.addLayout(actions)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([760, 640])
        root.addWidget(split, 1)
        for tile in self.tiles.values():
            self._idle_tile(tile)
        self._set_result_actions(False)

    # ------------------------------------------------------------------ state

    def refresh_cadets(self) -> None:
        current = self.cadet_box.currentData()
        self.cadet_box.clear()
        self.cadet_box.addItem(tr('— no cadet chosen —'), None)
        for c in self.store.cadets():
            label = c.name + (f" ({c.number})" if c.number else "")
            self.cadet_box.addItem(label, c.id)
        idx = self.cadet_box.findData(current)
        self.cadet_box.setCurrentIndex(max(idx, 0))

    def _position(self) -> Position:
        # Qt returns enum item data as a plain string; convert back.
        return Position(self.position_box.currentData())

    def _height(self) -> float:
        cid = self.cadet_box.currentData()
        cadet = self.store.cadet(cid) if cid else None
        return cadet.height_cm if cadet else self.settings.default_height_cm

    def _set_result_actions(self, enabled: bool) -> None:
        self.save_btn.setEnabled(enabled)
        self.pdf_btn.setEnabled(enabled)

    @staticmethod
    def _idle_tile(tile: CameraTile) -> None:
        tile.clear_frame(tr('{0} camera\npress Start live', tr(tile.title.capitalize())))

    def _clear_result(self, message: str) -> None:
        self.result = self.coaching = None
        self.advice.clear()
        self.badge.clear(message)
        self.rules.setRowCount(0)
        self.coach.clear(tr('Corrections appear here after an evaluation.'))
        self._set_result_actions(False)

    def _position_changed(self) -> None:
        if self.live is not None:
            self.live.set_position(self._position())
            self._clear_result(tr('Judging {0}…', tr(POSITION_TITLES[self._position()])))

    # -------------------------------------------------------------- commands

    def command_called(self, position) -> None:
        """The command has been spoken: judge the cadet on it."""
        self.apply_voice_command(position, False)

    def apply_voice_command(self, position, halt: bool) -> str:
        """Instructor's spoken command: halt stops the live feed; a drill command switches to
        that drill and starts evaluating. Returns a message."""
        if halt:
            if self.live is not None:
                self._toggle_live()
                return tr('Halt: live evaluation stopped')
            return tr('Halt')
        index = self.position_box.findData(position)
        if index >= 0:
            self.position_box.setCurrentIndex(index)
        title = tr(POSITION_TITLES[position])
        if self.live is None and getattr(self, "_stopping", None) is not None:
            return tr('{0}: cameras are still closing, say it again', title)
        if self.live is None:
            self._toggle_live()
            if self.live is None:  # no camera set up
                return tr('{0}: selected', title)
        else:  # keep the cameras and the locked cadet; judge afresh, even for the same drill
            self.live.set_position(position)
            self._clear_result(tr('Judging {0}…', title))
        return tr('{0}: evaluating live', title)

    def _show_result(self, best: PositionResult | None) -> None:
        self.result_fresh = best is not None  # False: what is shown was judged earlier, he is not being judged now
        if best is None:  # nothing to judge yet: keep the last result, if there is one, so it can be saved
            if self.result is not None and self.live is not None:
                self.badge.verdict.setText(tr("Last result") + " · " + tr(self.result.verdict))
            if self.result is None:
                self.badge.clear(tr('Watching for {0}…', tr(POSITION_TITLES[self._position()])))
            return
        self.result = best
        # whose result this is, and what the cameras showed: the page may move on before it is exported
        self.result_cadet = getattr(self, "_live_cadet", self.cadet_box.currentData())
        self.result_frames = dict(self.last_frames)
        self.result_from_phone = self.phone_view is not None
        commanded = self._position()
        detected = best.detected
        note = ""
        if detected and not compatible(commanded, detected):
            note = tr('Warning: commanded {0}, but the cadet looked like {1}. ', tr(POSITION_TITLES[commanded]), tr(POSITION_TITLES[detected]))
        detail = tr('{0}Held {1:.1f}–{2:.1f} s', note, best.hold.start, best.hold.end)
        if best.verdict == "INCOMPLETE":
            missing = ", ".join(tr(r.rule.title) for r in best.rules if r.rule.id in best.missing_essentials)
            detail += tr('. Only {0:.0%} of the checks could be judged', best.coverage) + (tr('; no camera saw: {0}', missing) if missing else "")
        detail += tr(" · Evidence quality {0:.0%}", best.confidence)
        self.badge.set_result(best.title, best.score, best.verdict, detail)
        self.rules.set_rules(rule_rows(best))
        self._set_result_actions(True)
        self.coaching = rule_coaching(best, self.settings.coach_language)  # instant, offline drill cues
        self.coach.show_coaching(self.coaching)
        self.coach.set_busy(False)

    def _ask_coach(self, auto: bool = False) -> None:
        if self.result is None:
            return
        retire(self.coach_worker)
        self.coach_worker = CoachWorker(self.result, self.settings, quiet=auto)
        self.coach_worker.done.connect(self._on_coaching)
        self.coach.set_busy(True)
        self.coach_worker.start()

    def _on_coaching(self, result, coaching) -> None:
        if result is not self.result:  # an older evaluation's answer
            return
        self.coach.set_busy(False)
        if coaching is None:  # AI coach not set up: keep the drill cues
            return
        self.coaching = coaching
        self.coach.show_coaching(coaching)

    def _statuses(self) -> dict[str, str]:
        return {r.rule.id: r.status for r in self.result.rules} if self.result else {}

    # ------------------------------------------------------------------ live

    def _portraits(self) -> list:
        """The chosen cadet's registered photos, front first, for recognising him on the cameras."""
        import cv2
        import numpy as np

        from backend.store.photos import load_photos
        from desktop.settings import data_dir

        cid = self.cadet_box.currentData()
        if not cid:
            return []
        photos = load_photos(data_dir(), cid)
        images = [photos[k] for k in ("front",) if k in photos]
        cadet = self.store.cadet(cid)
        if cadet is not None and cadet.photo:
            decoded = cv2.imdecode(np.frombuffer(cadet.photo, np.uint8), cv2.IMREAD_COLOR)
            if decoded is not None:
                images.append(decoded)
        return images

    def _signal_toggled(self, on: bool) -> None:
        self.settings.gesture_lock = on
        try:
            self.settings.save()
        except OSError:
            pass
        if self.live is not None:
            self.progress_label.setText(tr('Hand-signal setting applies the next time live is started'))

    def relock_target(self) -> None:
        if self.live is not None:
            self.live.relock()
            self._clear_result(tr('Waiting for the cadet'))
            self.progress_label.setText(tr('Re-locking: waiting for the hand signal') if self.settings.gesture_lock
                                        else tr('Re-locking: the next person in front of the cameras becomes the cadet'))

    def _phone_toggled(self, on: bool) -> None:
        if on:
            try:
                self.phone = PhoneBridge(self)
            except OSError as exc:
                self.phone_btn.setChecked(False)
                QMessageBox.warning(self, tr('Phone camera'), tr('The PC cannot listen for the phone: {0}', exc))
                return
            self.phone_label.setText(self.phone.description)
        elif self.phone is not None:
            if self.live is not None and self.phone_view is not None:
                self._toggle_live()
            self.phone.stop()
            self.phone = None
        self.phone_label.setVisible(self.phone is not None)

    def start_live(self, phone_view: str) -> None:
        """Start live with the phone as the only camera."""
        if self.live is None:
            self._toggle_live(phone_view)

    def _toggle_live(self, phone_view: str | None = None) -> None:
        if self.live is not None:
            self.live.stop()
            self._release_live(tr('Live stopped'))
            return
        if getattr(self, "_stopping", None) is not None:
            return  # the cameras of the last session are not free yet
        if phone_view is None and not any(dev.strip() for dev in self.settings.cameras.values()):
            if QMessageBox.question(self, tr('No camera set up'), tr('Set up the front and side cameras first. Open the Cameras page now?')) == QMessageBox.StandardButton.Yes:
                self.open_cameras.emit()
            return
        self._clear_result(tr('Watching for {0}…', tr(POSITION_TITLES[self._position()])))
        self.last_frames = {}
        for tile in self.tiles.values():
            tile.clear_frame()
        self.phone_view = phone_view
        cameras = {phone_view: "phone"} if phone_view else self.settings.cameras
        self.live = LiveWorker(cameras, self._position(), self._height(), self.settings, self._portraits(), self.cadet_box.currentData() is None,
                               phone=self.phone.hub if phone_view else None)
        if hasattr(self.live, "advice"):
            self.live.advice.connect(self._advice)
        self.live.frames.connect(self._on_live_frames)
        self.live.result.connect(lambda r: self._show_result(r))
        self.live.status.connect(self.progress_label.setText)
        self.live.failed.connect(self._on_live_failed)
        self.live.start()
        self._live_cadet = self.cadet_box.currentData()
        self.cadet_box.setEnabled(False)  # the lock, height and saved record are for this cadet
        self.relock_btn.setEnabled(True)
        self.run_btn.setText(tr('Stop live'))

    def _advice(self, hints):
        if self.sender() is not self.live:
            return
        titles = {"different": tr("Different drill"), "estimate": tr("ML estimate, experimental"),
                  "fault": tr("Check again")}
        self.advice.setText("\n".join(f"{titles[kind]} · {tr(label)} · {version} · {p:.0%}"
                                       for kind, label, version, p in hints))

    def _on_live_frames(self, frames: dict) -> None:
        statuses = self._statuses()
        for view, (image, pose) in frames.items():
            if view in self.tiles:
                label = view.upper()
                lock = getattr(self.live, "lock", None)
                if lock is not None:
                    label += f"  |  CADET {lock.camera_mode(view)}"
                drawn = overlay.draw(image, pose, statuses, label)
                self.last_frames[view] = drawn
                self.tiles[view].show_frame(drawn)
                if self.phone is not None and self.phone_view == view:
                    self.phone.hub.set_bones(bones_of(pose, image.shape, statuses))
        if self.live is not None:
            self.live.shown()

    def _release_live(self, message: str) -> None:
        """Let the live worker go; Start stays disabled until it has released the cameras."""
        self.advice.clear()
        worker, self.live = self.live, None
        if worker is None:
            return
        for signal in (worker.frames, worker.result, worker.status, worker.failed):
            try:
                signal.disconnect()  # nothing from the old session may reach the next one
            except (RuntimeError, TypeError):
                pass
        self.cadet_box.setEnabled(True)
        self.relock_btn.setEnabled(False)
        self.progress_label.setText(message)
        if worker.isRunning():
            self._stopping = worker
            self.run_btn.setEnabled(False)
            self.run_btn.setText(tr('Stopping…'))
            worker.finished.connect(self._live_finished)
            retire(worker)
            if not worker.isRunning():  # ended between the check and the connect
                self._live_finished()
        else:
            self._live_finished()

    def _live_finished(self) -> None:
        self._stopping = None
        self.run_btn.setEnabled(True)
        self.run_btn.setText(tr('Start live'))

    def _on_live_failed(self, message: str) -> None:
        self._release_live(tr('Live stopped'))  # the thread is still shutting down when this arrives
        QMessageBox.warning(self, tr('Live cameras'), message)

    def shutdown(self) -> None:
        if self.phone is not None:
            self.phone.stop()
            self.phone = None
        if self.live is not None:
            self.live.stop()
            self.live.wait(2000)
            retire(self.live)  # releasing cameras can take longer: never destroy a running thread
        retire(self.coach_worker)

    # --------------------------------------------------------------- results

    def _save(self) -> bool:
        """True once it is in the record."""
        if self.result is None:
            return False
        cid = self.cadet_box.currentData()
        if cid is None:
            QMessageBox.information(self, tr('Choose a cadet'), tr('Select the cadet this result belongs to.'))
            return False
        if cid != getattr(self, "_live_cadet", cid):
            QMessageBox.information(self, tr('Choose a cadet'),
                                    tr('Choose the cadet before starting live, so the lock and height used for scoring are theirs.'))
            return False
        coaching = self.coaching.as_text() if self.coaching is not None else None
        try:
            session = self.store.start_session("live", instructor=self.settings.instructor or None)
            self.store.save_result(session, cid, self.result, coaching=coaching)
        except sqlite3.Error as exc:  # e.g. the cadet was deleted meanwhile, or the disk is full
            QMessageBox.warning(self, tr('Not saved'), tr('The result could not be saved:\n{0}', exc))
            return False
        self.progress_label.setText(tr("Saved to {0}'s record.", self.cadet_box.currentText()))
        self.saved.emit()
        return True

    def _export_pdf(self) -> None:
        if self.result is None:
            return
        cadet = self.store.cadet(self.result_cadet) if self.result_cadet else None
        default = f"{(cadet.name if cadet else 'cadet').replace(' ', '_')}_{self.result.position.value}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr('Export report'), default, "PDF (*.pdf)")
        if not path:
            return
        self.export_pdf_to(Path(path))

    def export_pdf_to(self, path: Path) -> None:
        cadet = self.store.cadet(self.result_cadet) if self.result_cadet else None
        html_text = build_html(
            cadet=cadet.name if cadet else "—", unit=(cadet.unit if cadet and cadet.unit else self.settings.unit) or "—",
            instructor=self.settings.instructor or "—", position=tr(self.result.title), score=self.result.score,
            verdict=self.result.verdict, detected=tr(POSITION_TITLES[self.result.detected]) if self.result.detected else "—",
            source=tr('live cameras'), rules=rule_rows(self.result), snapshots=self.result_frames,
            coaching=coaching_html(self.coaching) if self.coaching is not None else "",
        )  # fmt: skip
        try:
            write_pdf(path, html_text)
        except OSError:
            QMessageBox.warning(self, tr("Export report"), tr("PDF not saved. Check disk space or choose another folder."))
            return
        self.progress_label.setText(tr('Report saved: {0}', path))
