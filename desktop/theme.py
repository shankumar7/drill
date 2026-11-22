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
    padding: 12px 18px; font-size: 11pt;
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
"""
