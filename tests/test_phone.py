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
