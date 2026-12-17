"""PDF report of one evaluation, rendered with Qt (no extra dependencies)."""

from __future__ import annotations

from backend.i18n import t as tr
import html
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF, QSizeF, QSaveFile
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

from desktop.theme import STATUS_COLOURS, STATUS_LABELS, VERDICT_COLOURS
from desktop.widgets import to_pixmap


FOOTNOTE = (
    "Measurements are converted from pixels using the cadet's height and are approximate (about ±10%) without "
    "floor-calibrated cameras. \"INSTRUCTOR\" items cannot be judged by camera. \"NO VIEW\" means no camera had a "
    "clear view of that body part. Salute checks marked \"standard practice\" are not spelled out in the précis and "
    "should be confirmed by the instructor."
)


def _png_data_uri(image_bgr: np.ndarray, max_w: int = 320) -> str:
    pix = to_pixmap(image_bgr)
    if pix.width() > max_w:
        pix = pix.scaledToWidth(max_w)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(buf, "PNG")
    return "data:image/png;base64," + bytes(data.toBase64()).decode()


ASSETS = Path(__file__).resolve().parent / "assets"
ORG_NAME = "Simulation Development Division (SDD), MCEME"


def _file_data_uri(path: Path) -> str:
    import base64

    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode() if path.exists() else ""


def _header() -> str:
    sdd, mdas = _file_data_uri(ASSETS / "sdd_logo.png"), _file_data_uri(ASSETS / "logo.png")
    left = f"<img src='{sdd}' height='64'/>" if sdd else ""
    right = f"<img src='{mdas}' height='64'/>" if mdas else ""
    return (
        "<table width='100%' style='margin-bottom:6px'><tr>"
        f"<td width='70'>{left}</td>"
        f"<td style='text-align:center'><b style='font-size:11pt;letter-spacing:1px'>{ORG_NAME.upper()}</b><br/>"
        f"<span style='color:#555'>{tr('SDD-MDAS · Military Drill Analysis System')}</span></td>"
        f"<td width='70' style='text-align:right'>{right}</td></tr></table><hr/>"
    )


def build_html(
    *, cadet: str, unit: str, instructor: str, position: str, score: float | None, verdict: str,
    detected: str, source: str, rules: list[dict], snapshots: dict[str, np.ndarray], coaching: str = "",
) -> str:  # fmt: skip
    colour = VERDICT_COLOURS.get(verdict, STATUS_COLOURS["fail"])
    rows = []
    for r in rules:
        value = "" if r.get("value") is None else f"{r['value']:.0f} {r.get('unit', '')}"
        rows.append(
            f"<tr><td style='background:{STATUS_COLOURS[r['status']]};color:white;text-align:center;font-weight:bold'>"
            f"{tr(STATUS_LABELS[r['status']])}</td><td>{html.escape(tr(r['title']))}<br/><i style='color:#666'>"
            f"“{html.escape(tr(r.get('instruction', '')))}”</i></td><td>{value}</td><td>{html.escape(r.get('target') or '')}</td>"
            f"<td>{html.escape(tr(r.get('view') or ''))}</td><td>{html.escape(r.get('ref') or '')}</td></tr>"
        )
    pics = "".join(
        f"<td style='padding:4px;text-align:center'><img src='{_png_data_uri(img)}' height='220'/><br/>{html.escape(tr(view))}</td>"
        for view, img in snapshots.items()
    )
    score_txt = "–" if score is None else f"{score:.0f}"
    return f"""
<html><body style="font-family:'Segoe UI',sans-serif;font-size:10pt">
{_header()}
<h2 style="margin:0">{tr('Drill Evaluation Report')}</h2>
<p style="color:#555;margin-top:2px">{datetime.now():%d %b %Y, %H:%M}</p>
<table cellpadding="4" style="margin-bottom:8px">
<tr><td><b>{tr('Cadet')}</b></td><td>{html.escape(cadet)}</td><td width="30"></td><td><b>{tr('Unit')}</b></td><td>{html.escape(unit)}</td></tr>
<tr><td><b>{tr('Position')}</b></td><td>{html.escape(position)}</td><td></td><td><b>{tr('Instructor')}</b></td><td>{html.escape(instructor)}</td></tr>
<tr><td><b>{tr('Recognised as')}</b></td><td>{html.escape(detected)}</td><td></td><td><b>{tr('Source')}</b></td><td>{html.escape(tr(source))}</td></tr>
</table>
<p style="font-size:20pt;font-weight:bold;color:{colour};margin:6px 0">{tr('Score')} {score_txt} — {tr(verdict)}</p>
<table><tr>{pics}</tr></table>
<table border="1" cellspacing="0" cellpadding="5" width="100%" style="border-collapse:collapse;border-color:#ccc">
<tr style="background:#e8e1cf"><th>{tr('Result')}</th><th>{tr('Check')}</th><th>{tr('Measured')}</th><th>{tr('Target')}</th><th>{tr('Camera')}</th><th>{tr('Précis')}</th></tr>
{"".join(rows)}
</table>
{f'<h3 style="margin:12px 0 4px 0">{tr('Coaching: path to a perfect position')}</h3>{coaching}' if coaching else ""}
<p style="color:#666;font-size:8.5pt">{html.escape(tr(FOOTNOTE), quote=False)}</p>
<p style="color:#666;font-size:8pt;text-align:center">{ORG_NAME} — {tr('Automated drill evaluation')}</p>
</body></html>"""


def write_pdf(path: str | Path, html_text: str) -> None:
    destination = QSaveFile(str(path))
    if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(destination.errorString())
    writer = QPdfWriter(destination)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait, QMarginsF(12, 12, 12, 12)))
    writer.setResolution(110)
    doc = QTextDocument()
    doc.setHtml(html_text)
    doc.setPageSize(QSizeF(writer.width(), writer.height()))
    doc.print_(writer)
    del writer
    if destination.size() == 0 or not destination.commit():
        raise OSError(destination.errorString())
