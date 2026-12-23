"""The phone server: pairing code, frames to the live worker, commands to the window."""

import json
import os
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from backend.phone import PhoneHub, PhoneServer
from backend.phone import server as server_module


def call(server, path, data=None, code=None):
    request = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", data=data,
                                     headers={"X-Code": server.code if code is None else code})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return json.loads(reply.read())


@pytest.fixture
def served():
    commands = []
    hub = PhoneHub(commands.append)
    server = PhoneServer(hub, port=0, host="127.0.0.1")
    yield hub, server, commands
    server.stop()


def status_of(server, path, **kwargs):
    with pytest.raises(urllib.error.HTTPError) as error:
        call(server, path, **kwargs)
    return error.value.code


def test_nothing_is_answered_without_the_code(served):
    hub, server, commands = served
    hub.set_catalogue([{"id": "savdhan", "title": "Savdhan"}], [{"id": 1, "name": "Private Name"}])
    assert status_of(server, "/hello", code="") == 401
    assert status_of(server, "/command", data=b'{"name": "start"}', code="nope") == 401
    hello = call(server, "/hello")
    assert not commands and hello["cadets"][0]["name"] == "Private Name"
    assert hello["protocol"] == server_module.PROTOCOL
    for _ in range(server_module.MAX_WRONG_CODES):
        status_of(server, "/hello", code="000000x")
    assert status_of(server, "/hello") == 403, "guessing stops for good, even with the right code"


def test_frames_reach_the_worker_and_commands_the_window(served):
    hub, server, commands = served
    arrived = []
    source = hub.source("front", clock_start=0.0, on_frame=lambda: arrived.append(1))
    assert not source.online
    jpeg = cv2.imencode(".jpg", np.zeros((120, 90, 3), np.uint8))[1].tobytes()
    hub.set_state({"live": True})
    hub.set_bones([[0, 0, 1, 1, "#00ff00"]])
    assert call(server, "/frame", data=jpeg)["bones"]
    frame = source.latest()
    assert arrived and frame.view == "front" and frame.image.shape == (120, 90, 3) and source.online
    assert source.latest() is None
    assert status_of(server, "/frame", data=b"not a picture") == 400
    call(server, "/command", data=json.dumps({"name": "start", "drill": "vishram"}).encode())
    assert commands == [{"name": "start", "drill": "vishram"}]
    assert status_of(server, "/command", data=b'{"name": "delete"}') == 400


def test_the_phone_works_the_evaluate_page(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from backend.drill.rules import Position
    from backend.store.db import Store
    from desktop.pages import evaluate as page_module
    from desktop.phone import PhoneBridge
    from desktop.settings import Settings
    from tests.test_desktop import IdleLive

    made = []

    class Live(IdleLive):
        def __init__(self, cameras, *args, phone=None):
            super().__init__()
            made.append((cameras, phone))

    monkeypatch.setattr(page_module, "LiveWorker", Live)
    monkeypatch.setattr("desktop.phone.PhoneServer", lambda hub, **kw: PhoneServer(hub, host="127.0.0.1", **kw))
    page = page_module.EvaluatePage(Store(tmp_path / "drill.db"), Settings(cameras={"front": "", "side": ""}))
    page.refresh_cadets()
    page.phone = PhoneBridge(page, port=0)
    page.phone._run({"name": "start", "drill": "vishram", "view": "side"})
    assert made == [({"side": "phone"}, page.phone.hub)] and page._position() == Position.VISHRAM
    page.phone.publish()
    assert page.phone.hub.state()["live"] and page.phone.hub.state()["drill"] == "vishram"
    page.phone._run({"name": "save"})
    assert page.phone.message  # said on the phone, no pop-up on the PC
    page.phone._run({"name": "stop"})
    app.processEvents()
    assert page.live is None and not page.phone.hub.state()["live"]
    page.shutdown()
    page.store.close()


def test_empty_frame_then_reconnect(served):
    hub, server, _ = served
    assert status_of(server, "/frame", data=b"") == 400
    assert call(server, "/hello")["protocol"] == server_module.PROTOCOL


def test_wrong_code_post_delivers_rejection_without_dispatch(served):
    _, server, commands = served
    for _ in range(8):
        assert status_of(server, "/command", data=b'{"name":"save"}', code="wrong") == 401
    assert not commands
    assert call(server, "/hello")["protocol"] == server_module.PROTOCOL


@pytest.fixture
def phone_page(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from backend.store.db import Store
    from desktop.pages import evaluate as page_module
    from desktop.phone import PhoneBridge
    from desktop.settings import Settings
    from tests.test_desktop import IdleLive

    class Live(IdleLive):
        def __init__(self, *_args, **_kw):
            super().__init__()

    monkeypatch.setattr(page_module, "LiveWorker", Live)
    monkeypatch.setattr("desktop.phone.PhoneServer", lambda hub, **kw: PhoneServer(hub, host="127.0.0.1", **kw))
    page = page_module.EvaluatePage(Store(tmp_path / "drill.db"), Settings(cameras={"front": "0", "side": ""}, coach_ai=False))
    page.cadet_ids = [page.store.add_cadet("Alpha"), page.store.add_cadet("Beta")]
    page.refresh_cadets()
    page.phone = PhoneBridge(page, port=0)
    yield page
    page.shutdown()
    app.processEvents()
    page.store.close()


def savdhan_result():
    from backend.drill.evaluator import evaluate
    from backend.drill.rules import Position
    from tests.test_drill_rules import front, hold, profile

    return evaluate(hold(front(), profile()), Position.SAVDHAN)[0]


def test_an_earlier_result_is_not_shown_as_the_current_one(phone_page):
    page, cadet = phone_page, phone_page.cadet_ids[0]
    page.phone._run({"name": "start", "drill": "savdhan", "view": "front", "cadet": cadet})
    page._show_result(savdhan_result())
    page.phone.publish()
    now = page.phone.hub.state()
    assert now["verdict"] == "PASS" and now["verdict_key"] == "PASS" and now["score"] is not None
    page._show_result(None)  # he walked out of the picture
    page.phone.publish()
    late = page.phone.hub.state()
    assert late["verdict"].startswith("Last result") and late["verdict_key"] == "" and late["score"] is None
    page.phone._run({"name": "save"})
    page.phone._run({"name": "save"})  # a second tap
    assert len(page.store.results(cadet)) == 1 and "Alpha" in page.phone.message


def test_the_phone_does_not_file_what_the_pc_cameras_judged(phone_page):
    page, cadet = phone_page, phone_page.cadet_ids[0]
    page.cadet_box.setCurrentIndex(page.cadet_box.findData(cadet))
    page._toggle_live()
    page._show_result(savdhan_result())
    page.phone._run({"name": "save"})
    assert not page.store.results(cadet) and page.phone.message
    assert page.phone.hub.state()["verdict"] == "" and page.phone.hub.state()["detail"] == ""
    assert page._save() and len(page.store.results(cadet)) == 1  # the PC itself still can


def test_a_choice_the_pc_does_not_know_starts_nothing(phone_page):
    page, good = phone_page, {"name": "start", "drill": "vishram", "view": "side", "cadet": phone_page.cadet_ids[0]}
    chosen = page.cadet_box.currentIndex(), page.position_box.currentIndex()
    for wrong in ({"cadet": 777}, {"drill": "missing"}, {"drill": None}, {"view": "bad"}):
        page.phone._run({**good, **wrong})
        assert page.live is None and page.phone.message
        assert (page.cadet_box.currentIndex(), page.position_box.currentIndex()) == chosen
    page.phone._run(good)
    assert page.live is not None and page.cadet_box.currentData() == good["cadet"] and not page.phone.message


def test_starting_for_another_cadet_ends_the_session_of_the_first(phone_page):
    page, (first, second) = phone_page, phone_page.cadet_ids
    page.phone._run({"name": "start", "drill": "savdhan", "view": "front", "cadet": first})
    session = page.live
    page.phone._run({"name": "start", "drill": "savdhan", "view": "front", "cadet": second})
    if page.live is None:  # the first camera was still closing
        page.phone._run({"name": "start", "drill": "savdhan", "view": "front", "cadet": second})
    assert page.live is not session and page._live_cadet == second
