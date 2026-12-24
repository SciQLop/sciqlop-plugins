"""Shows a time, or the data of an event, in SciQLop's plot panels."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

import numpy as np

from .measurements import Samples, why
from .model import ConjunctionError
from .orbits import epoch
from .places import Place
from .presentation import duration
from .quicklook import Row, data, quicklook, unknown

log = logging.getLogger(__name__)

_MARGIN = 0.15  # of the event, on each side
_VECTOR = ("#7f7f7f", "#1f77b4", "#ff7f0e", "#2ca02c")  # its length, then its components as SciQLop draws them
_NOTE_AT = (140.0, 12.0)  # px, right of the axis labels
_EVENT = "#223b82f6"  # a light blue, as in the results
_opened: dict[tuple, tuple[str, list[str]]] = {}
"""The panel of each event plotted so far, and what is not known of it."""
_SHORT = {"Parker Solar Probe": "Parker"}  # to fit along an axis


def names() -> list[str]:
    from SciQLop.user_api import plot
    return plot.list_plot_panels()


def _show_time(panel, start: datetime, stop: datetime) -> None:
    from SciQLop.core import TimeRange
    room = _MARGIN * max((stop - start).total_seconds(), 60.0)
    shown = TimeRange(start.timestamp() - room, stop.timestamp() + room)
    width = shown.stop() - shown.start()
    if 0 < panel.zoom_limit_seconds < width:  # it would silently show only the middle of the event
        panel.zoom_limit_seconds = width
    panel.time_range = shown


def show(name: Optional[str], start: datetime, stop: datetime) -> None:
    """In the panel with this name, or in a new one if there is none."""
    from SciQLop.user_api import plot
    _show_time((plot.plot_panel(name) if name is not None else None) or plot.create_plot_panel(), start, stop)


def _covers(product: str, start: float, stop: float) -> bool:
    import speasy
    cdaweb = getattr(speasy.inventories.flat_inventories, "cda", None)
    if cdaweb is None or not cdaweb.parameters:
        raise ConjunctionError("CDAWeb was down when Speasy started, or it is disabled. “Look up the wind” tries it again")
    index = cdaweb.parameters.get(product)
    return index is not None and epoch(index.start_date) <= stop and epoch(index.stop_date) >= start


def _unfold_legend(graph) -> None:
    """To show the name and color of each component. SciQLop does not wrap it, and SciQLopPlots up to 0.53 lacks it."""
    unfold = getattr(graph._impl, "set_legend_expanded", None)
    if unfold is not None:
        unfold(True)


def _name(row: Row) -> str:
    return f"{row.label}, {duration(abs(row.delay))} {'later' if row.delay > 0 else 'earlier'}" if row.delay else row.label


def _nothing(found: Optional[Samples]) -> bool:
    return found is None or not np.isfinite(found[1]).any()


def _note(plot):
    """A text at the top left, that takes no room."""
    from SciQLop.user_api.plot import CoordinateSystem, Text
    return Text(plot, "", *_NOTE_AT, coordinate_system=CoordinateSystem.Pixel)


class _Told:
    """The data of a row, whose plot says why it is empty."""

    def __init__(self, row: Row):
        self._row, self._said, self._written, self.plot = row, ("", ""), None, None

    def __call__(self, start: float, stop: float) -> Optional[Samples]:
        try:
            found = data(self._row, start, stop)
            self._say(note="No data at this time" if _nothing(found) else "")
            return found
        except Exception as e:
            log.warning("could not get the %s of %s", self._row.label, self._row.body, exc_info=True)
            self._say(problem=f"{why(e)}. Move the plot to try again.")
            return None

    def _say(self, problem: str = "", note: str = "") -> None:
        """Later, on the GUI thread: this one downloads, and must not wait for the other."""
        from PySide6.QtCore import QCoreApplication, QTimer
        if (problem, note) != self._said:
            self._said = problem, note
            QTimer.singleShot(0, QCoreApplication.instance(), lambda: self._show(problem, note))

    def _show(self, problem: str, note: str) -> None:
        from SciQLop.user_api.plot import OverlayLevel
        try:
            self._written = self._written or _note(self.plot)
            self._written.text = note
            self.plot.overlay.show(problem, level=OverlayLevel.Warning) if problem else self.plot.overlay.clear()
        except (RuntimeError, ValueError):
            log.debug("the plot was closed in the meantime", exc_info=True)


def _add(panel, row: Row) -> None:
    """Drawn from values rather than as a product of SciQLop, which would keep the fill values that some files do not declare."""
    from PySide6.QtGui import QColor
    told = _Told(row)
    plot, graph = panel.plot_function(told, name=_name(row), labels=row.labels,
                                      colors=[QColor(c) for c in (_VECTOR if row.vector else _VECTOR[1:2])])
    told.plot = plot
    _unfold_legend(graph)
    plot.set_axis_label("y", f"{_SHORT.get(row.body, row.body)}\n{row.label}", row.unit)


def _mark(panel, start: datetime, stop: datetime) -> None:
    """On every plot. A layer belongs to the panel; a line would vanish when Python forgets it."""
    from SciQLop.user_api.layers import Span

    def conjunction(shown_from: float, shown_to: float) -> list[Span]:
        return [Span(start.timestamp(), stop.timestamp(), color=_EVENT)]
    panel.add_layer(conjunction, scope="panel")


def _bring_forward(name: str) -> None:
    from PySide6QtAds import CDockWidget
    from SciQLop.user_api.gui import get_main_window
    widget = get_main_window().plot_panel(name)
    while widget is not None and not isinstance(widget, CDockWidget):
        widget = widget.parentWidget()
    if widget is not None:
        widget.toggleView(True)


def show_data(name: str, seen: list[Place], start: datetime, stop: datetime) -> list[str]:
    """The solar wind at each spacecraft, at the time of the reference, in its own panel. Gives what is not known, in words."""
    key = (*seen, start, stop)
    opened, missing = _opened.get(key, (None, []))
    if opened in names():
        _bring_forward(opened)
        return missing
    opened, missing = _plot(name, seen, start, stop)
    if opened is not None:
        _opened[key] = opened, missing
    return missing


def _plot(name: str, seen: list[Place], start: datetime, stop: datetime) -> tuple[Optional[str], list[str]]:
    """The name of the new panel, unless there is nothing to plot, and what is not known."""
    from SciQLop.user_api import plot
    rows = quicklook(seen, start.timestamp(), stop.timestamp(), _covers)
    if not rows:
        return None, unknown(seen, rows)
    panel = plot.create_plot_panel(name)
    _show_time(panel, start, stop)
    for row in rows:
        _add(panel, row)
    _mark(panel, start, stop)
    return panel.name, unknown(seen, rows)
