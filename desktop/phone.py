"""Connects the phone server to the Evaluate page: the phone's buttons work this
page, and what the page shows goes back to the phone."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QTimer, Signal

from backend.drill.rules import POSITION_TITLES, Position
from backend.i18n import t as tr
from backend.phone import PhoneHub, PhoneServer, lan_addresses
from backend.pose.skeleton import BONES
from desktop import overlay

IDLE_STOP_S = 20.0  # no picture from the phone for this long: stop live


def bones_of(pose, shape, statuses: dict) -> list:
    """The skeleton as lines in fractions of the frame, coloured like on the PC."""
    if pose is None:
        return []
    h, w = shape[:2]
    colours = overlay.joint_colours(statuses)
    lines = []
    for a, b in BONES:
        if pose.has(a, b):
            blue, green, red = colours.get(a) or colours.get(b) or overlay.GOOD
            (x1, y1), (x2, y2) = pose.xy(a), pose.xy(b)
            lines.append([round(float(x1) / w, 4), round(float(y1) / h, 4), round(float(x2) / w, 4), round(float(y2) / h, 4),
                          f"#{red:02x}{green:02x}{blue:02x}"])
    return lines


class PhoneBridge(QObject):
    command = Signal(object)  # emitted by a request thread, handled on the window's thread

    def __init__(self, page, port: int | None = None) -> None:
        super().__init__(page)
        self.page = page
        self.message = ""
        self.hub = PhoneHub(self.command.emit)
        self.command.connect(self._run)
        self.server = PhoneServer(self.hub) if port is None else PhoneServer(self.hub, port=port)
        self._started = 0.0
        self._saved = None  # the last result filed from the phone: a second tap must not file it twice
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.publish)
        self.timer.start(200)
        self.publish()

    @property
    def description(self) -> str:
        addresses = " / ".join(lan_addresses()) or "?"
        return tr('Phone app: address {0}, port {1}, code {2}', addresses, self.server.port, self.server.code)

    def stop(self) -> None:
        self.timer.stop()
        self.server.stop()

    @staticmethod
    def labels() -> dict:
        """The phone app's own texts, so it speaks the PC's language."""
        return {
            'check_updates': tr('Check for updates'),
            'up_to_date': tr('You have the latest version.'),
            'get_update': tr('Download update'),
            'update_failed': tr('Could not check for updates'),
            'address': tr('PC address (shown on the PC)'),
            'code': tr('Code'),
            'connect': tr('Connect to the PC'),
            'change_pc': tr('Change PC or code'),
            'cadet': tr('1. Cadet'),
            'drill': tr('2. Drill'),
            'stand': tr('This phone stands'),
            'front': tr('In front of the cadet'),
            'side': tr("At the cadet's side"),
            'start': tr('3. Start live'),
            'stop': tr('Stop live'),
            'save': tr('Save to cadet record'),
            'connected': tr('Connected. Stand the phone so the whole body is in the picture.'),
            'not_reached': tr('PC not reached'),
            'wrong_code': tr('The code was not accepted. Type the code now shown on the PC.'),
        }

    def publish(self) -> None:
        page = self.page
        live = page.live is not None and page.phone_view is not None
        if live and time.monotonic() - max(self.hub.last_frame, self._started) > IDLE_STOP_S:
            page._toggle_live()
            live = False
        drills = [{"id": p.value, "title": tr(POSITION_TITLES[p])} for p in Position]
        cadets = [{"id": page.cadet_box.itemData(i), "name": page.cadet_box.itemText(i)} for i in range(page.cadet_box.count())]
        self.hub.set_catalogue(drills, cadets, self.labels())
        state = {"live": live, "drill": page._position().value, "status": page.progress_label.text(), "message": self.message,
                 "verdict": "", "verdict_key": "", "score": None, "detail": page.badge.detail.text(), "corrections": ""}
        result = self._result()
        if result is not None:
            state.update(verdict=tr(result.verdict), verdict_key=result.verdict, score=None if result.score is None else round(result.score),
                         corrections=page.coaching.as_text() if page.coaching is not None else "")
            if not page.result_fresh:  # he is not in view: no score and no colour, so it cannot be taken for a new one
                state.update(verdict=tr("Last result") + " · " + tr(result.verdict), verdict_key="", score=None)
        elif page.result is not None:
            state["detail"] = ""  # it describes a result of the PC cameras
        self.hub.set_state(state)

    def _result(self):
        """The result on the page, if the phone was the camera. One from the PC cameras is not the phone's business."""
        return self.page.result if self.page.result is not None and self.page.result_from_phone else None

    def _run(self, command: dict) -> None:
        page = self.page
        name = command.get("name")
        self.message = ""
        if name == "start":
            self._start(command)
        elif name == "stop":
            if page.live is not None and page.phone_view is not None:
                page._toggle_live()
        elif name == "save":  # never a pop-up on the PC: the instructor is at the phone
            cadet = page.cadet_box.currentData()
            result = self._result()
            if result is None:
                self.message = tr('Nothing to save yet.')
            elif cadet is None or cadet != getattr(page, "_live_cadet", cadet):
                self.message = tr('Choose the cadet before starting live, so the lock and height used for scoring are theirs.')
            elif result is self._saved:
                self.message = tr("Saved to {0}'s record.", page.cadet_box.currentText())
            else:
                saved = page._save()
                self._saved = result if saved else self._saved
                self.message = page.progress_label.text() if saved else tr('Not saved')
        self.publish()

    def _start(self, command: dict) -> None:
        page = self.page
        cadet, view = page.cadet_box.findData(command.get("cadet")), command.get("view", "front")
        drill = page.position_box.findData(command.get("drill"))
        # check everything first: a cadet deleted meanwhile must not become "no cadet", nor an unknown drill the last one
        if cadet < 0 or drill < 0 or view not in ("front", "side"):
            self.message = tr('That cadet or drill is no longer on the PC. Connect again to get the new list.')
            return
        if page.live is not None and page.phone_view is None:
            self.message = tr('The PC cameras are running. Stop live on the PC first.')
            return
        if page.live is None and getattr(page, "_stopping", None) is not None:
            self.message = tr('The cameras are still closing, try again.')
            return
        if page.live is not None and (command.get("cadet") != page._live_cadet or view != page.phone_view):
            page._toggle_live()  # still running for another cadet or side: his result must not go to this one
            if getattr(page, "_stopping", None) is not None:
                self.message = tr('The cameras are still closing, try again.')
                return
        if page.live is None:
            page.cadet_box.setCurrentIndex(cadet)
        page.position_box.setCurrentIndex(drill)
        if page.live is None:
            self._started = time.monotonic()
            page.start_live(view)
