"""The real live worker, with a stand-in model: the other desktop tests replace the whole
worker, so only this one notices if its loop cannot run."""

import os
import time

import cv2
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", reason="Qt system libraries not available")

from backend.drill.rules import Position  # noqa: E402
from backend.phone import PhoneHub  # noqa: E402


@pytest.mark.parametrize("camera", ["video", "phone"])
def test_the_live_worker_reads_scores_and_reports(tmp_path, monkeypatch, camera):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from desktop import workers
    from desktop.settings import Settings

    monkeypatch.setattr(workers, "get_estimator", lambda _s: lambda image: [])
    video = tmp_path / "front.mp4"
    out = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 30, (320, 240))
    for _ in range(30):
        out.write(np.zeros((240, 320, 3), np.uint8))
    out.release()
    hub = PhoneHub()
    jpeg = cv2.imencode(".jpg", np.zeros((240, 320, 3), np.uint8))[1].tobytes()
    worker = workers.LiveWorker({"front": "phone" if camera == "phone" else str(video)}, Position.SAVDHAN, 172.0,
                                Settings(lock_target=False), phone=hub)
    frames, statuses, failures = [], [], []
    worker.frames.connect(lambda f: (frames.append(f), worker.shown()))
    worker.status.connect(statuses.append)
    worker.failed.connect(failures.append)
    worker.start()
    deadline = time.time() + 30
    while time.time() < deadline and not failures and (len(frames) < 3 or len(statuses) < 3):
        hub.push_jpeg(jpeg)
        app.processEvents()
        time.sleep(0.03)
    worker.stop()
    assert worker.wait(20000)
    app.processEvents()
    assert not failures and len(frames) >= 3 and len(statuses) >= 3


def test_an_answer_from_before_a_camera_dropped_out_is_not_shown(tmp_path, monkeypatch):
    """The score arrives after the camera went and came back: it belongs to what was seen before."""
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    from concurrent.futures import Future
    from types import SimpleNamespace

    from desktop import workers
    from desktop.settings import Settings
    from tests.test_drill_rules import front

    def run(offline: range, doubt: range = range(0), wrong_at: int = -1) -> list:
        now, answers, shown = [0.0], [], []
        lock = SimpleNamespace(select=lambda _v, _i, found, _t: found[0], status=lambda: "", in_doubt=lambda _t: tick.step in doubt,
                               take_wrong=lambda: {"front": 0.0} if tick.step == wrong_at else {})

        class Sync:
            def submit(self, fn, *args):
                done = Future()
                done.set_result(fn(*args))
                return done

            def shutdown(self, **_kw):
                pass

        class Judge(Sync):
            def submit(self, _fn, *_args):
                answers.append(Future())
                return answers[-1]

        source = SimpleNamespace(online=True, close=lambda: None)
        source.latest = lambda: SimpleNamespace(image=np.zeros((700, 600, 3), np.uint8), timestamp=now[0]) if source.online else None
        worker = workers.LiveWorker({"front": "0"}, Position.SAVDHAN, 172, Settings(lock_target=bool(doubt) or wrong_at > 0))

        class Tick:
            step = 0

            def wait(self, *_a):
                self.step += 1
                now[0] = self.step / 20
                source.online = self.step not in offline
                if self.step == 50:
                    answers[0].set_result(("the old answer", []))
                if self.step > 55:
                    worker.stop()

            def clear(self):
                pass

            set = clear

        worker._wake = tick = Tick()
        worker._make_lock = lambda: lock
        worker.result.connect(shown.append)
        monkeypatch.setattr(workers, "time", SimpleNamespace(monotonic=lambda: now[0]))
        monkeypatch.setattr(workers, "get_estimator", lambda _s: lambda _image: [front()])
        monkeypatch.setattr(workers, "LiveCameraSource", lambda *_a, **_k: source)
        monkeypatch.setattr(workers, "ThreadPoolExecutor", lambda **_k: Sync())
        monkeypatch.setattr(workers, "ProcessPoolExecutor", lambda **_k: Judge())
        worker.run()
        return shown

    assert "the old answer" in run(range(0))
    assert "the old answer" not in run(range(26, 40))
    # and none is shown while it is unsure who is followed, or once it was somebody else
    assert "the old answer" in run(range(0), doubt=range(30, 52))
    assert "the old answer" not in run(range(0), doubt=range(30, 90))
    assert "the old answer" not in run(range(0), wrong_at=40)
