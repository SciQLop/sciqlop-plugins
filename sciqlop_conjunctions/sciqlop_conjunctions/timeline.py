"""Every event of a search at a glance: a row per partner, along the whole period."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, Iterator, Mapping, Optional

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .model import Event
from .presentation import as_tooltip

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MOST_TICKS = 8
_MINUTE, _HOUR, _DAY = 60, 3600, 86400
_STEPS = [*(("%m-%d %H:%M", n * _MINUTE) for n in (1, 2, 5, 10, 30)), *(("%m-%d %H:%M", n * _HOUR) for n in (1, 3, 6, 12)),
          *(("%Y-%m-%d", n * _DAY) for n in (1, 2, 5, 10))]
_MONTH_STEPS = [*(("%Y-%m", n) for n in (1, 2, 3, 6)), *(("%Y", 12 * n) for n in (1, 2, 5, 10, 20, 50, 100))]
_THINNEST, _REACH, _GAP = 4.0, 4.0, 8.0  # px: of a bar, around it for a click, between texts
_NO_COLOR = QColor("#64748b")
_FAINT = 160

Ticks = list[tuple[datetime, str]]


def _every_seconds(start: datetime, stop: datetime, step: int) -> Iterator[datetime]:
    first = -(-(start - _EPOCH) // timedelta(seconds=step))
    last = (stop - _EPOCH) // timedelta(seconds=step)
    return (_EPOCH + timedelta(seconds=n * step) for n in range(first, min(last, first + _MOST_TICKS) + 1))


def _every_months(start: datetime, stop: datetime, step: int) -> Iterator[datetime]:
    dates = (datetime(m // 12, m % 12 + 1, 1, tzinfo=timezone.utc) for m in range(12 * start.year, 12 * stop.year + 12) if m % step == 0)
    return (date for date in dates if start <= date <= stop)


def ticks(start: datetime, stop: datetime) -> Ticks:
    """Round dates inside a period, as close as they can be read."""
    steps: list[tuple[Callable, str, int]] = [*((_every_seconds, *s) for s in _STEPS), *((_every_months, *s) for s in _MONTH_STEPS)]
    found: Ticks = []
    for dates, look, step in steps:
        found = [(date, date.strftime(look)) for date in dates(start, stop, step)]
        if len(found) <= _MOST_TICKS:
            break
    return found


class Timeline(QWidget):
    chosen = Signal(int)
    """Which event was clicked."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAccessibleName("Timeline of the events")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.show_events((), _EPOCH, _EPOCH, {})

    def show_events(self, events: tuple[Event, ...], start: datetime, stop: datetime, colors: Mapping[str, QColor]) -> None:
        self._events, self._start, self._stop, self._colors = events, start, stop, colors
        seen = {partner for event in events for partner in event.partners}
        self._partners = [*(p for p in colors if p in seen), *sorted(seen - set(colors))]
        self.selected: Optional[int] = None
        self.ticked = set(range(len(events)))
        self.setFixedHeight(self._row_height() * (len(self._partners) + 1))
        self.update()

    def select(self, index: Optional[int]) -> None:
        self.selected = index
        self.update()

    def tick(self, ticked: Iterable[int]) -> None:
        """The others are drawn hollow."""
        self.ticked = set(ticked)
        self.update()

    def _row_height(self) -> int:
        return self.fontMetrics().height() + 2

    def _left(self) -> float:
        return max(map(self.fontMetrics().horizontalAdvance, self._partners), default=0) + _GAP

    def _x(self, when: datetime) -> float:
        room = self.width() - self._left() - _GAP
        return self._left() + room * ((when - self._start) / (self._stop - self._start))

    def _bar(self, event: Event, partner: str) -> QRectF:
        left, right = self._x(event.start), self._x(event.stop)
        width = max(_THINNEST, right - left)
        return QRectF((left + right - width) / 2, self._row_height() * self._partners.index(partner) + 3, width, self._row_height() - 6)

    def bars(self) -> list[tuple[int, str, QRectF]]:
        """Where each event is drawn, once per partner."""
        return [(i, partner, self._bar(event, partner)) for i, event in enumerate(self._events) for partner in event.partners]

    def _under(self, at: QPoint) -> Optional[tuple[int, str]]:
        """The event, and the partner, nearest to the pointer."""
        def away(bar: QRectF) -> tuple[float, float]:
            return max(bar.left() - at.x(), at.x() - bar.right(), 0.0), abs(bar.center().x() - at.x())
        near = [(away(bar), i, partner) for i, partner, bar in self.bars()
                if bar.adjusted(-_REACH, -3, _REACH, 3).contains(at.toPointF())]
        return min(near)[1:] if near else None

    def mousePressEvent(self, event) -> None:
        under = self._under(event.position().toPoint())
        if under is not None and event.button() == Qt.LeftButton:
            self.chosen.emit(under[0])

    def event(self, event: QEvent) -> bool:
        if event.type() != QEvent.ToolTip:
            return super().event(event)
        under = self._under(event.pos())
        if under is None:
            QToolTip.hideText()
        else:
            found = self._events[under[0]]
            QToolTip.showText(event.globalPos(), as_tooltip(f"{under[1]}, {found.start:%Y-%m-%d %H:%M} to {found.stop:%Y-%m-%d %H:%M}"), self)
        return True

    def paintEvent(self, _) -> None:
        if self._events:
            painter = QPainter(self)
            self._draw_ticks(painter)
            self._draw_names(painter)
            self._draw_bars(painter)

    def _faded(self, color: QColor, alpha: int) -> QColor:
        faded = QColor(color)
        faded.setAlpha(alpha)
        return faded

    def _draw_ticks(self, painter: QPainter) -> None:
        metrics, row, text_color = self.fontMetrics(), self._row_height(), self.palette().text().color()
        bottom, free = row * len(self._partners), 0.0
        for when, text in ticks(self._start, self._stop):
            x, width = self._x(when), metrics.horizontalAdvance(text) + 2
            painter.setPen(self._faded(text_color, 40))
            painter.drawLine(int(x), 0, int(x), bottom)
            left = min(max(x - width / 2, 0.0), self.width() - width)
            if left >= free:
                painter.setPen(self._faded(text_color, 170))
                painter.drawText(QRectF(left, bottom, width, row), Qt.AlignCenter, text)
                free = left + width + _GAP

    def _draw_names(self, painter: QPainter) -> None:
        painter.setPen(self.palette().text().color())
        for i, partner in enumerate(self._partners):
            painter.drawText(QRectF(0, i * self._row_height(), self._left(), self._row_height()), Qt.AlignLeft | Qt.AlignVCenter, partner)

    def _draw_bars(self, painter: QPainter) -> None:
        for i, partner, bar in sorted(self.bars(), key=lambda drawn: drawn[0] == self.selected):  # the selected one on top
            selected = i == self.selected
            color = self._colors.get(partner, _NO_COLOR)
            painter.setPen(self.palette().text().color() if selected else color if i not in self.ticked else Qt.NoPen)
            painter.setBrush(self._faded(color, 255 if selected else _FAINT) if i in self.ticked else Qt.NoBrush)
            painter.drawRect(bar)
