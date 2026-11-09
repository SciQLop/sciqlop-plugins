"""A coloured dot per project: synced, on its way, stopped, or not joined. Drawn here rather than
taken from SciQLop's theme, which has no status icons."""
from __future__ import annotations

from functools import cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

COLOURS = {
    "synced": "#3fa34d",
    "connecting": "#e0a526",
    "offline": "#e0a526",
    "unauthorized": "#d0453a",
    "no_access": "#d0453a",
    "not joined": "#9a9a9a",
}
SIZE = 16


@cache
def status_dot(status: str) -> QIcon:
    pixmap = QPixmap(SIZE, SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(COLOURS.get(status, COLOURS["offline"])))
    painter.drawEllipse(3, 3, SIZE - 6, SIZE - 6)
    painter.end()
    return QIcon(pixmap)
