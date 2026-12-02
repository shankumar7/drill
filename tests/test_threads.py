import gc
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_retired_slow_thread_is_not_destroyed_while_running():
    """Stopping 3 cameras can outlast a short wait; dropping the QThread then used to
    abort the whole app ("QThread: Destroyed while thread is still running")."""
    from PySide6.QtCore import QCoreApplication, QThread

    from desktop.threads import _ALIVE, retire, wait_all

    app = QCoreApplication.instance() or QCoreApplication([])

    class SlowStop(QThread):
        def run(self):
            time.sleep(1.5)  # e.g. DirectShow releasing several USB cameras

    worker = SlowStop()
    worker.start()
    worker.wait(100)  # the page's short wait times out
    assert worker.isRunning()
    retire(worker)
    worker = None  # the page forgets it, exactly as before the fix
    gc.collect()
    deadline = time.monotonic() + 5
    while _ALIVE and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)
    wait_all(1000)
    assert not _ALIVE  # it finished and was released; the process is still alive
