"""The spacecraft of one event seen from above the Sun, with the Earth at the bottom."""
from __future__ import annotations

from typing import Mapping, Optional

import numpy as np
from PySide6.QtCore import QLineF, QPointF, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from .places import MOST_WOUND, Place, Wind, earth, spiral
from .presentation import duration, number

_SUN, _EARTH = QColor("#eab308"), QColor("#64748b")
_MARGIN, _DOT, _GAP = 16.0, 5.0, 4.0
_EARTH_DOT = 8.0  # seen around a spacecraft at L1, which is on it at this scale
_LEAST_REACH = 1.05  # au: the Earth is always there, to know where one looks from
_EARTH_VISIBLE = 10.0  # au: beyond, it would be on the Sun
_SAME_TIME = 60.0
_HIGH_LATITUDE = 10.0


def _rings(reach: float) -> list[float]:
    step = next((s for s in (0.5, 1, 2, 5, 10, 20, 50) if reach / s < 4), 100)
    return [r for r in np.arange(step, reach, step)]


def _latitude(place: Place) -> str:
    return f"{abs(place.latitude):.0f}° {'north' if place.latitude > 0 else 'south'}"


def _first_free(beside: list[QRectF], taken: list[QRectF], area: QRectF) -> QRectF:
    """The nearest to one of the wanted places, up or down, inside the area, where a label covers no other."""
    step = beside[0].height() / 2
    for i in range(80):
        for wanted in beside:
            moved = wanted.translated(0, step * ((i + 1) // 2) * (1 if i % 2 else -1))
            if area.contains(moved) and not any(moved.intersects(other) for other in taken):
                return moved
    return beside[-1]


class MapView(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAccessibleName("Map of the event")
        self.setMinimumSize(200, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setToolTip("Seen from above the Sun's north pole, at the best match. Each spacecraft is drawn when it sees "
                        "the event, at its real distance from the Sun, whatever its latitude. Dashed: magnetic field lines (Parker spirals).")
        self.show_places([], Wind({}, ""), {})

    def sizeHint(self) -> QSize:
        return QSize(300, 300)

    def show_places(self, places: list[Place], wind: Wind, colors: Mapping[str, QColor]) -> None:
        self._places, self._wind, self._colors = places, wind, colors
        self._earth = earth(places[0].when) if places else None
        self._reach = max(_LEAST_REACH, *(p.distance for p in places)) if places else _LEAST_REACH
        self.setAccessibleDescription("; ".join(f"{p.body}: {number(p.distance)} AU, {_latitude(p)}" for p in places)
                                      or "The positions are not known")
        self.update()

    def bodies(self) -> list[str]:
        return [p.body for p in self._places]

    def _drawn(self) -> list[Place]:
        hidden = self._earth is None or "Earth" in self.bodies() or self._reach > _EARTH_VISIBLE
        return self._places if hidden else [*self._places, self._earth]

    def _caption_height(self) -> float:
        return 2.5 * self.fontMetrics().height()

    def caption_rect(self) -> QRectF:
        height = self._caption_height()
        return QRectF(0, self.height() - height, self.width(), height)

    def shows_field_lines(self) -> bool:
        return self._reach <= MOST_WOUND

    def caption(self) -> str:
        if not self.shows_field_lines():
            return f"Field lines are not drawn beyond {MOST_WOUND:g} AU"
        speeds = sorted({number(self._wind.speeds[body]) for body in self.bodies()}, key=float)
        between = " and " if len(speeds) == 2 else " to "
        return f"Field lines at {between.join(dict.fromkeys((speeds[0], speeds[-1])))} km/s ({self._wind.source})"

    def point(self, longitude: float, distance: float) -> QPointF:
        """Where a place is on the screen; the longitude is in the frame of the places."""
        height = self.height() - self._caption_height()
        scale = (min(self.width(), height) / 2 - _MARGIN) / self._reach
        angle = np.radians(longitude - (self._earth.longitude if self._earth else 0))
        return QPointF(self.width() / 2 + scale * distance * np.sin(angle), height / 2 + scale * distance * np.cos(angle))

    def position(self, body: str) -> QPointF:
        place = next(p for p in self._drawn() if p.body == body)
        return self.point(place.longitude, place.distance)

    def _dot(self, body: str) -> QRectF:
        at, radius = self.position(body), _EARTH_DOT if body == "Earth" else _DOT
        return QRectF(at.x() - radius, at.y() - radius, 2 * radius, 2 * radius)

    def text_of(self, body: str) -> str:
        place = next(p for p in self._drawn() if p.body == body)
        delay = place.when - self._places[0].when
        return ", ".join([body, *([_latitude(place)] if abs(place.latitude) >= _HIGH_LATITUDE else []),
                          *([f"{duration(abs(delay))} {'later' if delay > 0 else 'earlier'}"] if abs(delay) >= _SAME_TIME else [])])

    def _ring_radius(self, ring: float) -> float:
        return self.point(self._earth.longitude, ring).y() - self.point(0, 0).y()

    def ring_labels(self) -> dict[str, QRectF]:
        """Just above each circle, over the Sun."""
        sun, metrics = self.point(0, 0), self.fontMetrics()
        texts = {f"{ring:g} AU": self._ring_radius(ring) for ring in _rings(self._reach)}
        return {text: QRectF(sun.x() + 3, sun.y() - radius - metrics.height(), metrics.horizontalAdvance(text) + 2, metrics.height())
                for text, radius in texts.items()}

    def _beside(self, body: str) -> list[QRectF]:
        """To the right of its dot, or else to the left."""
        dot, metrics = self._dot(body), self.fontMetrics()
        size = QSizeF(metrics.horizontalAdvance(self.text_of(body)) + 2, metrics.height())
        top = dot.center().y() - size.height() / 2
        return [QRectF(QPointF(left, top), size) for left in (dot.right() + _GAP, max(0.0, dot.left() - _GAP - size.width()))]

    def labels(self) -> dict[str, QRectF]:
        """Where each name is written: next to its dot, inside the widget, over no dot and no other text."""
        placed: dict[str, QRectF] = {}
        area = QRectF(0, 0, self.width(), self.caption_rect().top())
        sun = QRectF(self.point(0, 0) - QPointF(_DOT + 1, _DOT + 1), QSizeF(2 * _DOT + 2, 2 * _DOT + 2))
        taken = [sun, *self.ring_labels().values(), *(self._dot(p.body) for p in self._drawn())]
        for body in (p.body for p in self._drawn()):
            placed[body] = _first_free(self._beside(body), [*taken, *placed.values()], area)
        return placed

    def links(self) -> dict[str, QLineF]:
        """From a dot to its name, when there was no room next to it."""
        ends = {body: (self.position(body), name) for body, name in self.labels().items()}
        return {body: QLineF(dot, QPointF(min(max(dot.x(), name.left()), name.right()), name.center().y()))
                for body, (dot, name) in ends.items() if abs(name.center().y() - dot.y()) > 1}

    def paintEvent(self, _) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self._places:
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, "The positions are not known")
            return
        self._draw_rings(painter)
        for place in self._places if self.shows_field_lines() else ():
            self._draw_spiral(painter, place)
        self._draw_links(painter)
        self._draw_bodies(painter)
        self._draw_caption(painter)

    def _faint(self) -> QColor:
        color = QColor(self.palette().text().color())
        color.setAlpha(70)
        return color

    def _color(self, body: str) -> QColor:
        return self._colors.get(body, _EARTH if body == "Earth" else self.palette().text().color())

    def _draw_rings(self, painter: QPainter) -> None:
        painter.setPen(QPen(self._faint(), 1))
        for radius in map(self._ring_radius, _rings(self._reach)):
            painter.drawEllipse(self.point(0, 0), radius, radius)
        for text, rect in self.ring_labels().items():
            painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)

    def _draw_spiral(self, painter: QPainter, place: Place) -> None:
        color = QColor(self._color(place.body))
        color.setAlpha(150)
        painter.setPen(QPen(color, 1, Qt.DashLine))
        painter.drawPolyline(QPolygonF([self.point(*at) for at in zip(*spiral(place, self._wind.speeds[place.body], self._reach))]))

    def _from_below(self) -> list[str]:
        """The Earth, then the partners, then the reference: what matters most is never hidden."""
        return sorted((p.body for p in reversed(self._drawn())), key=lambda body: body != "Earth")

    def _draw_links(self, painter: QPainter) -> None:
        painter.setPen(QPen(self._faint(), 1))
        painter.drawLines(list(self.links().values()))

    def _draw_bodies(self, painter: QPainter) -> None:
        painter.setPen(Qt.NoPen)
        painter.setBrush(_SUN)
        painter.drawEllipse(self.point(0, 0), _DOT + 1, _DOT + 1)
        for body in self._from_below():
            painter.setBrush(self._color(body))
            painter.drawEllipse(self._dot(body))
        painter.setPen(self.palette().text().color())
        for body, rect in self.labels().items():
            painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, self.text_of(body))

    def _draw_caption(self, painter: QPainter) -> None:
        painter.setPen(self.palette().text().color())
        painter.drawText(self.caption_rect(), Qt.AlignCenter | Qt.TextWordWrap, self.caption())
