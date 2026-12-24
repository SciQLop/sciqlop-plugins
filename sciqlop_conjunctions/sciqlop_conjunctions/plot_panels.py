"""Shows a time, or the data of an event, in SciQLop's plot panels."""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Optional

from .model import ConjunctionError
from .orbits import epoch
from .places import Place
from .quicklook import Row, quicklook, unknown

_MARGIN = 0.15  # of the event, on each side
_COMPONENTS = ("#1f77b4", "#ff7f0e", "#2ca02c")  # as SciQLop draws a vector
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
    known = speasy.inventories.flat_inventories.cda.parameters
    if not known:
        raise ConjunctionError("Speasy has no product of CDAWeb: the server was down when Speasy started, or it is disabled")
    index = known.get(product)
    return index is not None and epoch(index.start_date) <= stop and epoch(index.stop_date) >= start


def _paths(products: Iterable[str]) -> dict[str, list[str]]:
    """Where products of CDAWeb are in SciQLop's products tree, which has the names of Speasy's."""
    import speasy
    from speasy.core.inventory.indexes import ParameterIndex
    wanted, found = set(products), {}

    def explore(node, path: list[str]) -> None:
        for key, child in vars(node).items():
            where = [*path, getattr(child, "name", key)]
            if isinstance(child, ParameterIndex):
                if child.spz_uid() in wanted:
                    found[child.spz_uid()] = where
            elif hasattr(child, "__dict__"):
                explore(child, where)
    explore(speasy.inventories.tree.cda, ["speasy", "cda"])
    return found


def _loaded(paths: Iterable[list[str]]) -> bool:
    """SciQLop fills its products tree in the background after it starts."""
    from SciQLopPlots import ProductsModel
    return all(ProductsModel.node(path) is not None for path in paths)


def _colors(row: Row) -> list[dict]:
    """Of components drawn one by one: SciQLop would give theirs in the order the data arrives."""
    from PySide6.QtGui import QColor
    return [{"colors": [QColor(color)]} for color in _COMPONENTS] if len(row.products) > 1 else [{}]


def _unfold_legend(graph) -> None:
    """To show the name and color of each component. SciQLop does not wrap it, and SciQLopPlots up to 0.53 lacks it."""
    unfold = getattr(graph._impl, "set_legend_expanded", None)
    if unfold is not None:
        unfold(True)


def _add(panel, row: Row, paths: dict[str, list[str]]) -> None:
    shift = {"time_offset": row.delay} if row.delay else {}
    (first, look), *others = zip((paths[p] for p in row.products), _colors(row))
    plot, graph = panel.plot_product(first, **shift, **look)
    index = len(panel.plots) - 1
    for path, look in others:
        panel.plot_product(path, plot_index=index, **shift, **look)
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
    paths = _paths(p for row in rows for p in row.products)
    if not _loaded(paths.values()):
        raise ConjunctionError("SciQLop is still loading its products, try again in a moment")
    panel = plot.create_plot_panel(name)
    _show_time(panel, start, stop)
    for row in rows:
        _add(panel, row, paths)
    _mark(panel, start, stop)
    return panel.name, unknown(seen, rows)
