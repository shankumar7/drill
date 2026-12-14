"""Sidebar line icons, drawn with QPainter so they share one weight, size and style."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

SIZE = 24


def _draw(name: str, p: QPainter) -> None:
    """Icons on a 24x24 grid."""
    path = QPainterPath()
    if name == "dashboard":  # four tiles
        for x, y, w, h in ((3, 3, 8, 10), (13, 3, 8, 6), (13, 11, 8, 10), (3, 15, 8, 6)):
            p.drawRoundedRect(QRectF(x, y, w, h), 1.5, 1.5)
    elif name == "evaluate":  # target
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawEllipse(QPointF(12, 12), 5, 5)
        p.drawPoint(QPointF(12, 12))
    elif name == "squad":  # three people
        for cx, r in ((12, 3.2), (5, 2.6), (19, 2.6)):
            p.drawEllipse(QPointF(cx, 8 if cx == 12 else 9.5), r, r)
        path.moveTo(6.5, 20); path.cubicTo(6.5, 13.5, 17.5, 13.5, 17.5, 20)
        path.moveTo(2.5, 18); path.cubicTo(2.5, 14, 6, 13.5, 6, 13.5)
        path.moveTo(21.5, 18); path.cubicTo(21.5, 14, 18, 13.5, 18, 13.5)
        p.drawPath(path)
    elif name == "cadets":  # one person with a card line
        p.drawEllipse(QPointF(12, 8), 4, 4)
        path.moveTo(4, 21); path.cubicTo(4, 13, 20, 13, 20, 21)
        p.drawPath(path)
    elif name == "history":  # clock with back-arrow
        p.drawEllipse(QPointF(12, 12), 9, 9)
        path.moveTo(12, 7); path.lineTo(12, 12); path.lineTo(16, 14)
        p.drawPath(path)
    elif name == "cameras":  # camera body
        p.drawRoundedRect(QRectF(2.5, 6.5, 19, 13), 2.5, 2.5)
        p.drawEllipse(QPointF(12, 13), 3.6, 3.6)
        path.moveTo(8, 6.5); path.lineTo(9.5, 4); path.lineTo(14.5, 4); path.lineTo(16, 6.5)
        p.drawPath(path)
    elif name == "record":  # record button ring
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.setBrush(p.pen().color())
        p.drawEllipse(QPointF(12, 12), 4, 4)
    elif name == "calibration":  # crosshair
        p.drawEllipse(QPointF(12, 12), 6.5, 6.5)
        for a, b in (((12, 2), (12, 7)), ((12, 17), (12, 22)), ((2, 12), (7, 12)), ((17, 12), (22, 12))):
            p.drawLine(QPointF(*a), QPointF(*b))
    elif name == "mic":
        p.drawRoundedRect(QRectF(9, 2.5, 6, 11), 3, 3)
        path.moveTo(5.5, 11); path.cubicTo(5.5, 19, 18.5, 19, 18.5, 11)
        path.moveTo(12, 17.5); path.lineTo(12, 21.5)
        path.moveTo(8.5, 21.5); path.lineTo(15.5, 21.5)
        p.drawPath(path)
    elif name == "settings":  # sliders
        for y, x in ((6, 8), (12, 16), (18, 10)):
            p.drawLine(QPointF(3, y), QPointF(21, y))
            p.setBrush(QColor("#37451f"))
            p.drawEllipse(QPointF(x, y), 2.6, 2.6)
            p.setBrush(Qt.BrushStyle.NoBrush)


def _pixmap(name: str, color: str, scale: int = 3) -> QPixmap:
    pix = QPixmap(SIZE * scale, SIZE * scale)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(scale, scale)
    pen = QPen(QColor(color), 1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    _draw(name, p)
    p.end()
    return pix


def nav_icon(name: str, normal: str = "#e6dcc3", active: str = "#ffffff") -> QIcon:
    icon = QIcon()
    icon.addPixmap(_pixmap(name, normal), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_pixmap(name, active), QIcon.Mode.Normal, QIcon.State.On)
    return icon
