"""Start the desktop app:  python -m desktop"""

import logging
import sys

from PySide6.QtWidgets import QApplication

from desktop.main_window import MainWindow
from desktop.theme import STYLE


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = QApplication(sys.argv)
    app.setApplicationName("Drill Evaluation")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
