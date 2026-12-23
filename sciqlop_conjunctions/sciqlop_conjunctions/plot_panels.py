"""Shows a time in SciQLop's plot panels."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

_MARGIN = 0.15  # of the event, on each side


def names() -> list[str]:
    from SciQLop.user_api import plot
    return plot.list_plot_panels()


def show(name: Optional[str], start: datetime, stop: datetime) -> None:
    """In the panel with this name, or in a new one if there is none."""
    from SciQLop.core import TimeRange
    from SciQLop.user_api import plot
    panel = (plot.plot_panel(name) if name is not None else None) or plot.create_plot_panel()
    room = _MARGIN * max((stop - start).total_seconds(), 60.0)
    shown = TimeRange(start.timestamp() - room, stop.timestamp() + room)
    width = shown.stop() - shown.start()
    if 0 < panel.zoom_limit_seconds < width:  # it would silently show only the middle of the event
        panel.zoom_limit_seconds = width
    panel.time_range = shown
