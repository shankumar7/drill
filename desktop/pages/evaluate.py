"""Evaluate page: choose a source, a position and a cadet; see the cameras and the result."""

from __future__ import annotations

from backend.i18n import t as tr
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from backend.coach import rule_coaching
from backend.drill.evaluator import Observation, PositionResult
from backend.drill.rules import POSITION_TITLES, Position
from backend.drill.take import EXPECTED_POSITION
from backend.media.sources import VideoFileSource
from backend.store.db import Store
from desktop import overlay
from desktop.threads import retire
from desktop.report import build_html, write_pdf
from desktop.settings import Settings
from desktop.widgets import CameraGrid, CameraTile, CoachPanel, RuleTable, ScoreBadge, coaching_html, rule_rows
from desktop.workers import CoachWorker, LiveWorker, TakeWorker

VIEWS = ("front", "side")


class EvaluatePage(QWidget):
    saved = Signal()  # a result was saved to a cadet's record
    call_command = Signal(object)  # Position to call through the speaker

    def __init__(self, store: Store, settings: Settings) -> None:
        super().__init__()
        self.store = store
        self.settings = settings
        self.take = None
        self.result: PositionResult | None = None
        self.sources: dict[str, VideoFileSource] = {}
        self.poses: dict[str, dict[int, object]] = {}
        self.worker: TakeWorker | None = None
        self.live: LiveWorker | None = None
        self.coaching = None
        self.coach_worker: CoachWorker | None = None
        self.t = 0.0
        self.t_end = 0.0
        self.last_frames: dict = {}
        self._build()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        for keys, action in (
            ("Space", self._toggle_play),
            ("Ctrl+O", self._choose_take),
            ("Ctrl+E", self._run),
            ("Ctrl+S", self._save),
            ("Ctrl+P", self._export_pdf),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)

    # ------------------------------------------------------------------ layout

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr('Evaluate'))
        title.setObjectName("PageTitle")
        root.addWidget(title)

        bar = QHBoxLayout()
        self.source_box = QComboBox()
        self.source_box.addItems([tr('Recorded take'), tr('Live cameras')])
        self.source_box.currentIndexChanged.connect(self._source_changed)
        self.open_btn = QPushButton(tr('Open take folder…'))
        self.open_btn.clicked.connect(self._choose_take)
        self.take_label = QLabel(tr('No take selected'))
        self.take_label.setObjectName("Muted")
        self.position_box = QComboBox()
        for p in Position:
            self.position_box.addItem(tr(POSITION_TITLES[p]), p)
        self.position_box.currentIndexChanged.connect(self._position_changed)
        self.cadet_box = QComboBox()
        self.run_btn = QPushButton(tr('Evaluate'))
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self._run)
        for w, label in ((self.source_box, tr('Source')), (self.position_box, tr('Commanded position')), (self.cadet_box, tr('Cadet'))):
            box = QVBoxLayout()
            cap = QLabel(label)
            cap.setObjectName("Muted")
            box.addWidget(cap)
            box.addWidget(w)
            bar.addLayout(box)
        open_box = QVBoxLayout()
        open_box.addWidget(self.take_label)
        open_row = QHBoxLayout()
        open_row.addWidget(self.open_btn)
        self.recent_box = QComboBox()
        self.recent_box.setMinimumWidth(200)
        self.recent_box.setToolTip(tr('Recently opened takes'))
        self.recent_box.activated.connect(self._recent_chosen)
        open_row.addWidget(self.recent_box)
        open_box.addLayout(open_row)
        bar.addLayout(open_box)
        bar.addStretch(1)
        self.call_btn = QPushButton(tr('🔊 Call command'))
        self.call_btn.setToolTip(tr('Say the commanded position through the speaker in Hindi; with live cameras, then evaluate it'))
        self.call_btn.clicked.connect(lambda: self.call_command.emit(self._position()))
        bar.addWidget(self.call_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        bar.addWidget(self.run_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        self.relock_btn = QPushButton(tr('Re-lock cadet'))
        self.relock_btn.setToolTip(tr('Live: forget the locked cadet; the next person in front of the cameras is learned'))
        self.relock_btn.clicked.connect(self.relock_target)
        bar.addWidget(self.relock_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        self.signal_box = QCheckBox(tr('Lock by hand signal'))
        self.signal_box.setToolTip(tr('Live: evaluate the person who raises one hand above the head, then the other'))
        self.signal_box.setChecked(self.settings.gesture_lock)
        self.signal_box.toggled.connect(self._signal_toggled)
        bar.addWidget(self.signal_box, alignment=Qt.AlignmentFlag.AlignBottom)
        root.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("Muted")
        root.addWidget(self.progress)
        root.addWidget(self.progress_label)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.tiles = {v: CameraTile(v) for v in VIEWS}
        left_layout.addWidget(CameraGrid(list(self.tiles.values())), 1)
        playback = QHBoxLayout()
        self.play_btn = QPushButton(tr('▶  Play'))
        self.play_btn.clicked.connect(self._toggle_play)
        self.hold_btn = QPushButton(tr('Jump to hold'))
        self.hold_btn.clicked.connect(self._jump_to_hold)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderMoved.connect(self._seek)
        self.time_label = QLabel("0.0 s")
        for w in (self.play_btn, self.hold_btn):
            playback.addWidget(w)
        playback.addWidget(self.slider, 1)
        playback.addWidget(self.time_label)
        left_layout.addLayout(playback)
        split.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        self.badge = ScoreBadge()
        right_layout.addWidget(self.badge)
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
        self._refresh_recent()
        self._set_result_actions(False)
        self._set_playback(False)

    # ------------------------------------------------------------------ state

    def refresh_cadets(self) -> None:
        current = self.cadet_box.currentData()
        self.cadet_box.clear()
        self.cadet_box.addItem(tr('— not recorded —'), None)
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

    def _set_playback(self, enabled: bool) -> None:
        for w in (self.play_btn, self.hold_btn, self.slider):
            w.setEnabled(enabled)

    def _source_changed(self) -> None:
        live = self.source_box.currentIndex() == 1
        if not live and self.live is not None:
            self._toggle_live()  # leaving live mode: release the cameras
        self.open_btn.setVisible(not live)
        self.take_label.setVisible(not live)
        self.recent_box.setVisible(not live)
        self.run_btn.setText(tr('Start live') if live else tr('Evaluate'))
        self._set_playback(not live and bool(self.sources))

    def _clear_result(self, message: str) -> None:
        self.result = self.coaching = None
        self.badge.clear(message)
        self.rules.setRowCount(0)
        self.coach.clear(tr('Corrections appear here after an evaluation.'))
        self._set_result_actions(False)

    def _position_changed(self) -> None:
        if self.live is not None:
            self.live.set_position(self._position())
            self._clear_result(tr('Judging {0}…', tr(POSITION_TITLES[self._position()])))

    # -------------------------------------------------------------- recorded

    def _choose_take(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr('Choose a take folder (with front/side/back.mp4)'))
        if path:
            self.set_take(Path(path))

    def _refresh_recent(self) -> None:
        self.recent_box.blockSignals(True)
        self.recent_box.clear()
        self.recent_box.addItem(tr('Recent takes…'), None)
        for p in self.settings.recent_takes:
            if Path(p).is_dir():
                self.recent_box.addItem(f"{Path(p).parent.name} / {Path(p).name}", p)
        self.recent_box.blockSignals(False)

    def _recent_chosen(self, index: int) -> None:
        path = self.recent_box.itemData(index)
        if path:
            self.set_take(Path(path))
        self.recent_box.setCurrentIndex(0)

    def set_take(self, path: Path) -> None:
        self.take_dir = path
        self.take_label.setText(f"{path.parent.name} / {path.name}")
        self.settings.remember_take(str(path))
        try:
            self.settings.save()
        except OSError:
            pass
        self._refresh_recent()
        expected = EXPECTED_POSITION.get(path.parent.name.lower())
        if expected is not None:
            self.position_box.setCurrentIndex(self.position_box.findData(expected))

    def command_called(self, position) -> None:
        """The command has been spoken: with live cameras, judge the cadet on it."""
        if self.source_box.currentIndex() == 1:
            self.apply_voice_command(position, False)

    def apply_voice_command(self, position, halt: bool) -> str:
        """Instructor's spoken command: halt stops the live feed; a drill command switches to
        that drill and starts evaluating (live cameras, or the chosen take). Returns a message."""
        live_source = self.source_box.currentIndex() == 1
        if halt:
            if self.live is not None:
                self._toggle_live()
                return tr('Halt: live evaluation stopped')
            return tr('Halt')
        index = self.position_box.findData(position)
        if index >= 0:
            self.position_box.setCurrentIndex(index)
        title = tr(POSITION_TITLES[position])
        if live_source:
            if self.live is None and getattr(self, "_stopping", None) is not None:
                return tr('{0}: cameras are still closing, say it again', title)
            if self.live is None:
                self._toggle_live()
            else:  # keep the cameras and the locked cadet; judge afresh, even for the same drill
                self.live.set_position(position)
                self._clear_result(tr('Judging {0}…', title))
            return tr('{0}: evaluating live', title)
        if getattr(self, "take_dir", None) and self.run_btn.isEnabled():
            self._run()
            return tr('{0}: evaluating take', title)
        return tr('{0}: selected', title)

    def _run(self) -> None:
        if self.source_box.currentIndex() == 1:
            self._toggle_live()
            return
        if not getattr(self, "take_dir", None):
            QMessageBox.information(self, tr('Choose a take'), tr('Open a take folder first (it should contain front/side/back .mp4 files).'))
            return
        self._stop_playback()
        self.run_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.badge.clear(tr('Evaluating…'))
        self.rules.setRowCount(0)
        retire(self.worker)
        self.worker = TakeWorker(self.take_dir, self._position(), self._height(), self.settings)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_ok.connect(self._on_take_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_progress(self, message: str, pct: int) -> None:
        self.progress_label.setText(message)
        self.progress.setValue(pct)

    def _on_failed(self, message: str) -> None:
        self.run_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.progress_label.setText("")
        self.badge.clear(tr('Evaluation failed'))
        QMessageBox.warning(self, tr('Evaluation failed'), message)

    def _on_take_done(self, take, results, best: PositionResult | None) -> None:
        self.run_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.take = take
        for src in self.sources.values():
            src.close()
        self.sources = {v: VideoFileSource(p, v, take.offsets.get(v, 0.0)) for v, p in take.videos.items()}
        self.poses = {v: {} for v in take.videos}
        for o in take.observations:
            self.poses[o.view][round((o.t - take.offsets[o.view]) * take.fps[o.view])] = o.pose
        self.t_end = max(s.end for s in self.sources.values())
        for v, tile in self.tiles.items():
            if v not in self.sources:
                tile.clear_frame(tr('{0} camera\nnot recorded', tr(v.capitalize())))
        self._show_result(best, n_holds=len(results))
        parts = [f"{v} {o:+.2f} s" if take.aligned.get(v, True) else tr('{0} NOT aligned (sound unclear)', v) for v, o in take.offsets.items()]
        self.progress_label.setText(tr('Views aligned on audio: ') + ", ".join(parts))
        self._set_playback(True)
        self._jump_to_hold()

    def _show_result(self, best: PositionResult | None, n_holds: int | None = None) -> None:
        self.result = best
        if best is None:
            self.badge.clear(tr('No held position found'))
            self.rules.setRowCount(0)
            self.coaching = None
            self.coach.clear(tr('No held position found, so there is nothing to coach yet.'))
            self._set_result_actions(False)
            return
        commanded = self._position()
        detected = best.detected
        note = ""
        if detected and commanded and detected != commanded and not (commanded == Position.AARAM_SE and detected == Position.VISHRAM):
            note = tr('Warning: commanded {0}, but the cadet looked like {1}. ', tr(POSITION_TITLES[commanded]), tr(POSITION_TITLES[detected]))
        detail = tr('{0}Held {1:.1f}–{2:.1f} s', note, best.hold.start, best.hold.end)
        if n_holds is not None:
            detail += tr(' ({0} hold{1} found)', n_holds, 's' if n_holds != 1 else '')
        if best.verdict == "INCOMPLETE":
            missing = ", ".join(tr(r.rule.title) for r in best.rules if r.rule.id in best.missing_essentials)
            detail += tr('. Only {0:.0%} of the checks could be judged', best.coverage) + (tr('; no camera saw: {0}', missing) if missing else "")
        self.badge.set_result(best.title, best.score, best.verdict, detail)
        self.rules.set_rules(rule_rows(best))
        self._set_result_actions(True)
        self.coaching = rule_coaching(best, self.settings.coach_language)  # instant, offline drill cues
        self.coach.show_coaching(self.coaching)
        self.coach.set_busy(False)
        # A recorded take is coached by the AI straight away; live results change every
        # second, so there the instructor asks for it with the button.
        if n_holds is not None and self.settings.coach_ai and self.settings.coach_language == "English":
            self._ask_coach(auto=True)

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

    # -------------------------------------------------------------- playback

    def _statuses(self) -> dict[str, str]:
        return {r.rule.id: r.status for r in self.result.rules} if self.result else {}

    def _render(self) -> None:
        if not self.sources:
            return
        statuses = self._statuses()
        in_hold = self.result is not None and self.result.hold.start <= self.t <= self.result.hold.end
        self.last_frames = {}
        for view, src in self.sources.items():
            if view not in self.tiles:  # the back view of an older take is evaluated but not shown
                continue
            frame = src.frame_at(self.t)
            if frame is None:
                self.tiles[view].clear_frame(tr('{0} camera\n(not recording at {1:.1f} s)', tr(view.capitalize()), self.t))
                continue
            pose = self.poses.get(view, {}).get(frame.index)
            label = f"{view.upper()}  {self.t:5.1f}s" + ("  HOLD" if in_hold else "")
            image = overlay.draw(frame.image, pose, statuses if in_hold else None, label)
            self.last_frames[view] = image
            self.tiles[view].show_frame(image)
        self.time_label.setText(f"{self.t:.1f} s")
        if self.t_end > 0:
            self.slider.blockSignals(True)
            self.slider.setValue(int(1000 * self.t / self.t_end))
            self.slider.blockSignals(False)

    def _tick(self) -> None:
        self.t += self.timer.interval() / 1000.0
        if self.t > self.t_end:
            self.t = 0.0
        self._render()

    def _toggle_play(self) -> None:
        if not self.sources:
            return
        if self.timer.isActive():
            self._stop_playback()
        else:
            self.timer.start(33)
            self.play_btn.setText(tr('❚❚  Pause'))

    def _stop_playback(self) -> None:
        self.timer.stop()
        self.play_btn.setText(tr('▶  Play'))

    def _seek(self, value: int) -> None:
        self.t = self.t_end * value / 1000.0
        self._render()

    def _jump_to_hold(self) -> None:
        if self.result is not None:
            self.t = (self.result.hold.start + self.result.hold.end) / 2
        self._render()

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

    def _toggle_live(self) -> None:
        if self.live is not None:
            self.live.stop()
            self._release_live(tr('Live stopped'))
            return
        if getattr(self, "_stopping", None) is not None:
            return  # the cameras of the last session are not free yet
        self._stop_playback()
        self.last_frames = {}
        for tile in self.tiles.values():
            tile.clear_frame()
        self.live = LiveWorker(self.settings.cameras, self._position(), self._height(), self.settings, self._portraits(), self.cadet_box.currentData() is None)
        self.live.frames.connect(self._on_live_frames)
        self.live.result.connect(lambda r: self._show_result(r))
        self.live.status.connect(self.progress_label.setText)
        self.live.failed.connect(self._on_live_failed)
        self.live.start()
        self._live_cadet = self.cadet_box.currentData()
        self.cadet_box.setEnabled(False)  # the lock, height and saved record are for this cadet
        self.run_btn.setText(tr('Stop live'))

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
        if self.live is not None:
            self.live.shown()

    def _release_live(self, message: str) -> None:
        """Let the live worker go; Start stays disabled until it has released the cameras."""
        worker, self.live = self.live, None
        if worker is None:
            return
        for signal in (worker.frames, worker.result, worker.status, worker.failed):
            try:
                signal.disconnect()  # nothing from the old session may reach the next one
            except (RuntimeError, TypeError):
                pass
        self.cadet_box.setEnabled(True)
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
        self.run_btn.setText(tr('Start live') if self.source_box.currentIndex() == 1 else tr('Evaluate'))

    def _on_live_failed(self, message: str) -> None:
        self._release_live(tr('Live stopped'))  # the thread is still shutting down when this arrives
        QMessageBox.warning(self, tr('Live cameras'), message)

    def shutdown(self) -> None:
        if self.live is not None:
            self.live.stop()
            self.live.wait(2000)
            retire(self.live)  # releasing cameras can take longer: never destroy a running thread
        if self.worker is not None and self.worker.isRunning():
            self.worker.wait(5000)
            retire(self.worker)
        retire(self.coach_worker)

    # --------------------------------------------------------------- results

    def _save(self) -> None:
        if self.result is None:
            return
        cid = self.cadet_box.currentData()
        if cid is None:
            QMessageBox.information(self, tr('Choose a cadet'), tr('Select the cadet this result belongs to.'))
            return
        if self.source_box.currentIndex() == 1 and cid != getattr(self, "_live_cadet", cid):
            QMessageBox.information(self, tr('Choose a cadet'),
                                    tr('Choose the cadet before starting live, so the lock and height used for scoring are theirs.'))
            return
        source = f"take: {self.take_dir.parent.name}/{self.take_dir.name}" if self.source_box.currentIndex() == 0 else "live"
        coaching = self.coaching.as_text() if self.coaching is not None else None
        try:
            session = self.store.start_session(source, instructor=self.settings.instructor or None)
            self.store.save_result(session, cid, self.result, coaching=coaching)
        except sqlite3.Error as exc:  # e.g. the cadet was deleted meanwhile, or the disk is full
            QMessageBox.warning(self, tr('Not saved'), tr('The result could not be saved:\n{0}', exc))
            return
        self.progress_label.setText(tr("Saved to {0}'s record.", self.cadet_box.currentText()))
        self.saved.emit()

    def _export_pdf(self) -> None:
        if self.result is None:
            return
        cadet = self.store.cadet(self.cadet_box.currentData()) if self.cadet_box.currentData() else None
        default = f"{(cadet.name if cadet else 'cadet').replace(' ', '_')}_{self.result.position.value}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr('Export report'), default, "PDF (*.pdf)")
        if not path:
            return
        self.export_pdf_to(Path(path))

    def export_pdf_to(self, path: Path) -> None:
        if self.source_box.currentIndex() == 0:  # recorded: snapshot the middle of the hold
            self._jump_to_hold()
        cadet = self.store.cadet(self.cadet_box.currentData()) if self.cadet_box.currentData() else None
        source = f"{self.take_dir.parent.name}/{self.take_dir.name}" if self.source_box.currentIndex() == 0 else tr('live cameras')
        html_text = build_html(
            cadet=cadet.name if cadet else "—", unit=(cadet.unit if cadet and cadet.unit else self.settings.unit) or "—",
            instructor=self.settings.instructor or "—", position=tr(self.result.title), score=self.result.score,
            verdict=self.result.verdict, detected=tr(POSITION_TITLES[self.result.detected]) if self.result.detected else "—",
            source=source, rules=rule_rows(self.result), snapshots=dict(self.last_frames),
            coaching=coaching_html(self.coaching) if self.coaching is not None else "",
        )  # fmt: skip
        write_pdf(path, html_text)
        self.progress_label.setText(tr('Report saved: {0}', path))
