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
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
