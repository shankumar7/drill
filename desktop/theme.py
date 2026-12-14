"""Colours and the Qt style sheet."""

OLIVE = "#4b5d2a"
OLIVE_DARK = "#36431e"
SAND = "#e8e1cf"
INK = "#1d2318"
PANEL = "#f6f4ee"
BORDER = "#d4ccb6"
MUTED = "#6b6f63"

STATUS_COLOURS = {
    "pass": "#2e7d32",
    "marginal": "#b7791f",
    "fail": "#c62828",
    "not_evaluable": "#8a8f84",
    "not_measurable": "#5c6bc0",
}
VERDICT_COLOURS = {
    "PASS": "#2e7d32",
    "NEEDS WORK": "#c62828",
    "WRONG POSITION": "#c62828",
    "INCOMPLETE": "#b7791f",
    "NOT EVALUABLE": "#8a8f84",
}
STATUS_LABELS = {
    "pass": "PASS",
    "marginal": "CLOSE",
    "fail": "FAIL",
    "not_evaluable": "NO VIEW",
    "not_measurable": "INSTRUCTOR",
}

STYLE = f"""
QWidget {{ font-family: "Segoe UI", "Noto Sans", sans-serif; font-size: 10pt; color: {INK}; }}
QMainWindow, QStackedWidget > QWidget {{ background: {PANEL}; }}
#Sidebar {{ background: {OLIVE_DARK}; }}
#Sidebar QPushButton {{
    color: {SAND}; background: transparent; border: none; text-align: left;
    padding: 12px 18px; font-size: 11pt; spacing: 14px;
}}
#Sidebar QPushButton:checked {{ background: {OLIVE}; color: white; font-weight: 600; }}
#Sidebar QPushButton:hover:!checked {{ background: #44522a; }}
#AppTitle {{ color: white; font-size: 14pt; font-weight: 700; padding: 18px 18px 4px 18px; }}
#AppSubtitle {{ color: {SAND}; font-size: 9pt; padding: 0 18px 18px 18px; }}
#PageTitle {{ font-size: 16pt; font-weight: 700; }}
#Muted {{ color: {MUTED}; }}
#Card {{ background: white; border: 1px solid {BORDER}; border-radius: 8px; }}
QPushButton {{
    background: white; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 14px;
}}
QPushButton:hover {{ border-color: {OLIVE}; }}
QPushButton#Primary {{ background: {OLIVE}; color: white; border: 1px solid {OLIVE_DARK}; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {OLIVE_DARK}; }}
QPushButton#Primary:disabled {{ background: #c9cdbd; border-color: #c9cdbd; color: #f4f4ef; }}
QPushButton#Danger {{ background: #b3261e; color: white; border: 1px solid #8c1d18; font-weight: 700; }}
QPushButton#Danger:hover {{ background: #8c1d18; }}
QPushButton#Danger:disabled {{ background: #d9b3b0; border-color: #d9b3b0; }}
QPushButton:disabled {{ color: #a0a39a; background: #efede6; }}
QComboBox, QLineEdit, QDoubleSpinBox, QSpinBox {{
    background: white; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px; min-height: 20px;
}}
QTableWidget {{ background: white; border: 1px solid {BORDER}; border-radius: 8px; gridline-color: #eee9dc; }}
QHeaderView::section {{ background: {SAND}; border: none; padding: 6px; font-weight: 600; }}
QProgressBar {{ border: 1px solid {BORDER}; border-radius: 6px; background: white; text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {OLIVE}; border-radius: 5px; }}
QSlider::groove:horizontal {{ height: 6px; background: {BORDER}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {OLIVE}; width: 14px; margin: -5px 0; border-radius: 7px; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding-top: 10px; background: white; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; font-weight: 600; }}
#Hero {{
    border-radius: 12px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {OLIVE_DARK}, stop:1 {OLIVE});
}}
QPushButton#HeroPrimary {{ background: {SAND}; color: {OLIVE_DARK}; border: none; font-weight: 700; padding: 8px 18px; }}
QPushButton#HeroPrimary:hover {{ background: white; }}
QPushButton#HeroButton {{ background: transparent; color: white; border: 1px solid {SAND}; padding: 8px 18px; }}
QPushButton#HeroButton:hover {{ background: rgba(255, 255, 255, 0.12); }}
#SidebarFooter {{ color: #cfd6bf; font-size: 8.5pt; padding: 8px 18px; }}
QTableWidget {{ alternate-background-color: #faf8f2; selection-background-color: #dfe6cf; selection-color: {INK}; }}
QTableWidget::item {{ padding: 4px; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}

/* Dialogs, message boxes and drop-down lists: always light background, dark text,
   so they stay readable when the operating system is in dark mode. */
QDialog, QMessageBox, QInputDialog, QFileDialog {{ background: {PANEL}; }}
QMessageBox QLabel, QDialog QLabel {{ color: {INK}; font-size: 11pt; }}
QMessageBox QPushButton, QDialog QPushButton {{ min-width: 80px; padding: 7px 16px; font-size: 10.5pt; }}
QComboBox {{ color: {INK}; }}
QComboBox QAbstractItemView, QListView, QTreeView, QListWidget {{
    background: white; color: {INK}; border: 1px solid {BORDER};
    selection-background-color: {OLIVE}; selection-color: white; outline: 0;
}}
QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 2px 8px; }}
QMenu {{ background: white; color: {INK}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {OLIVE}; color: white; }}
QLineEdit, QDoubleSpinBox, QSpinBox, QTextEdit, QPlainTextEdit {{ color: {INK}; }}
QLineEdit::placeholder {{ color: {MUTED}; }}
QTableWidget {{ color: {INK}; }}
QTabWidget::pane {{ background: white; border: 1px solid {BORDER}; border-radius: 8px; top: -1px; }}
QTabBar::tab {{ background: {SAND}; color: {INK}; border: 1px solid {BORDER}; border-bottom: none;
    padding: 8px 18px; margin-right: 3px; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background: white; color: {OLIVE_DARK}; font-weight: 700; }}
QTabBar::tab:hover:!selected {{ background: #efe9da; }}
QCheckBox {{ color: {INK}; spacing: 8px; }}
"""


def light_palette():
    """A fixed light palette: Qt otherwise copies the system's dark-mode colours into
    dialogs and pop-up lists, which gives dark text on a dark background."""
    from PySide6.QtGui import QColor, QPalette

    p = QPalette()
    roles = {
        QPalette.Window: PANEL, QPalette.WindowText: INK, QPalette.Base: "#ffffff",
        QPalette.AlternateBase: "#faf8f2", QPalette.Text: INK, QPalette.Button: "#ffffff",
        QPalette.ButtonText: INK, QPalette.ToolTipBase: INK, QPalette.ToolTipText: "#ffffff",
        QPalette.Highlight: OLIVE, QPalette.HighlightedText: "#ffffff",
        QPalette.PlaceholderText: MUTED, QPalette.BrightText: "#ffffff",
    }
    for role, colour in roles.items():
        p.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor("#a0a39a"))
    return p
