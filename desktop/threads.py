"""Safe lifetimes for background QThreads, and crash logging.

Qt aborts the whole app ("QThread: Destroyed while thread is still running")
if a QThread object is deleted while its thread still runs. Stopping several
cameras can take longer than any fixed wait (DirectShow releases each USB camera
in about a second), so a stopped thread must never be dropped early: ``retire``
keeps it referenced until it has really finished.
"""

from __future__ import annotations

import faulthandler
import logging
import logging.handlers
import sys
import threading

from PySide6.QtCore import QThread, QtMsgType, qInstallMessageHandler

_ALIVE: set[QThread] = set()
LOGGER = logging.getLogger("drilleval")


def retire(thread: QThread | None) -> None:
    """Forget a thread safely: if it is still running, keep it alive until it ends."""
    if thread is None or not thread.isRunning():
        return
    _ALIVE.add(thread)
    thread.finished.connect(lambda t=thread: _ALIVE.discard(t))
    if not thread.isRunning():  # finished before the connection was installed
        _ALIVE.discard(thread)


def wait_all(timeout_ms: int = 8000) -> None:
    """On exit: give every retired thread time to finish."""
    for thread in list(_ALIVE):
        if not thread.wait(timeout_ms):
            LOGGER.warning("Waiting for %s to finish safely", thread.objectName())
            thread.wait()
        _ALIVE.discard(thread)  # queued finished may not run during shutdown


_fault_file = None  # kept open for faulthandler


def install_crash_logging(log_dir) -> None:
    """Log to ``<data>/logs/app.log``: Python errors, Qt warnings and fatal crashes."""
    global _fault_file
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(log_dir / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(threadName)s]: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    _fault_file = open(log_dir / "crash.log", "a", encoding="utf-8")  # noqa: SIM115
    faulthandler.enable(_fault_file, all_threads=True)  # native crashes: stack of every thread

    def excepthook(exc_type, exc, tb):
        LOGGER.critical("Unhandled error", exc_info=(exc_type, exc, tb))

    sys.excepthook = excepthook
    threading.excepthook = lambda args: LOGGER.critical(
        "Unhandled error in thread %s", args.thread.name if args.thread else "?",
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )  # fmt: skip

    levels = {
        QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO, QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR, QtMsgType.QtFatalMsg: logging.CRITICAL,
    }  # fmt: skip

    def qt_handler(mode, context, message):
        logging.getLogger("qt").log(levels.get(mode, logging.WARNING), message)
        if mode == QtMsgType.QtFatalMsg:
            for h in root.handlers:
                h.flush()

    qInstallMessageHandler(qt_handler)
    LOGGER.info("App started")
