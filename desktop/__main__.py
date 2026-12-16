"""Start the desktop app:  python -m desktop"""

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from backend.i18n import set_language, t as tr
from desktop.language_dialog import choose_language
from desktop.main_window import MainWindow
from desktop.settings import data_dir
from desktop.threads import install_crash_logging
from desktop.theme import STYLE, light_palette


class _QtButtons(QTranslator):
    """Qt ships no Hindi for its standard dialog buttons."""

    def translate(self, context, source, disambiguation=None, n=-1):  # noqa: N802
        # never "": PySide takes that as the translation, which leaves the button blank
        return tr(source) if context == "QPlatformTheme" else source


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

    settings = Settings.load()
    choose_language(settings)  # before anything is shown in words
    set_language(settings.coach_language)
    buttons = _QtButtons()
    app.installTranslator(buttons)  # Qt's own Yes / No / Save buttons
    splash = SplashScreen()
    splash.show()
    splash.set_progress(2, tr('Loading settings…'))
    splash.set_progress(5, tr('Opening database…'))
    try:
        store, warning = open_store(data_dir() / "drill.db")
        if warning:
            logging.getLogger("drilleval").error(warning)
            splash.add_warning(warning)
    except Exception as exc:  # noqa: BLE001 - e.g. the disk is read-only: run with a throwaway database
        logging.getLogger("drilleval").exception("Database failed to open")
        splash.add_warning(tr('Database error: {0}. Results will not be saved this session.', exc))
        from backend.store.db import Store

        store = Store(":memory:")
    holder: dict = {}

    def open_main(result) -> None:
        splash.set_progress(98, tr('Building interface…'))
        window = MainWindow(settings=settings, store=store, startup=result)
        holder["window"] = window
        window.showMaximized()  # full screen area, title bar keeps minimize
        splash.dismiss()

    splash.finished.connect(open_main)
    splash.start(settings)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
