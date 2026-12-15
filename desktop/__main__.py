"""Start the desktop app:  python -m desktop"""

import logging
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from desktop.main_window import MainWindow
from desktop.settings import data_dir
from desktop.threads import install_crash_logging
from desktop.theme import STYLE, light_palette


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    install_crash_logging(data_dir() / "logs")
    if sys.platform == "win32":  # own taskbar entry and icon instead of Python's
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SDD.MCEME.DrillEvaluation")
    app = QApplication(sys.argv)
    app.setApplicationName("Drill Evaluation")
    app.setStyle("Fusion")
    app.setPalette(light_palette())
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "app.ico")))
    from desktop.settings import Settings
    from desktop.startup import SplashScreen
    from backend.store.db import open_store

    splash = SplashScreen()
    splash.show()
    splash.set_progress(2, "Loading settings…")
    settings = Settings.load()
    splash.set_progress(5, "Opening database…")
    try:
        store, warning = open_store(data_dir() / "drill.db")
        if warning:
            logging.getLogger("drilleval").error(warning)
            splash.add_warning(warning)
    except Exception as exc:  # noqa: BLE001 - e.g. the disk is read-only: run with a throwaway database
        logging.getLogger("drilleval").exception("Database failed to open")
        splash.add_warning(f"Database error: {exc}. Results will not be saved this session.")
        from backend.store.db import Store

        store = Store(":memory:")
    holder: dict = {}

    def open_main(result) -> None:
        splash.set_progress(98, "Building interface…")
        window = MainWindow(settings=settings, store=store, startup=result)
        holder["window"] = window
        window.showMaximized()  # full screen area, title bar keeps minimize
        splash.dismiss()

    splash.finished.connect(open_main)
    splash.start(settings)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
