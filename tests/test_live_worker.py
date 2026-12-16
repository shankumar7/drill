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
