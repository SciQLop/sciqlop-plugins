"""The link between a plot panel and the Fit Inspector: a line at the spectrum shown, that can be dragged."""
import shiboken6
from PySide6.QtGui import QColor, QCursor

from .moments_fit import SPECIES_LABELS

_LINE_COLOR = QColor("#ef4444")
_TOOLTIP = "Spectrum shown in the MSA Fit Inspector. Drag this line to see another one."


def _plot_at(panel, mouse):
    for plot in panel.plots:
        widget = plot._impl
        if hasattr(widget, "key_at_pixel") and widget.rect().contains(widget.mapFromGlobal(mouse)):  # SciQLop 0.15
            return plot
    return None


def time_at(panel, mouse) -> float:
    """The time under the mouse, or the middle of the panel when it is elsewhere."""
    plot = _plot_at(panel, mouse)
    time = plot._impl.key_at_pixel(plot._impl.mapFromGlobal(mouse).x()) if plot else float("nan")
    return time if time == time else panel.time_range.center()


def _msa_species(path: str) -> set:
    parts = path.lower().split("//")
    return {species for species in SPECIES_LABELS if "msa" in parts and any(species in part for part in parts)}


def species_at(panel, mouse) -> "str | None":
    """The ions of the plot under the mouse, None when it shows several or none."""
    plot = _plot_at(panel, mouse)
    paths = [graph._impl.property("sqp_product_path") or "" for graph in plot.graphs] if plot else []
    found = set().union(*map(_msa_species, paths))
    return found.pop() if len(found) == 1 else None


def under_mouse(panel) -> tuple:
    mouse = QCursor.pos()
    return time_at(panel, mouse), species_at(panel, mouse)


class PanelLink:
    def __init__(self, inspector):
        self._inspector = inspector
        self._line = None
        self._busy = False  # each side moves the other: only the one the user touches leads
        inspector.record_shown.connect(self._follow_inspector)

    @property
    def position(self) -> "float | None":
        return self._line.position() if self._has_line() else None

    def attach(self, panel_impl, time: float) -> None:
        self.detach()
        if hasattr(panel_impl, "vertical_line"):  # SciQLop 0.15
            self._line = panel_impl.vertical_line(time, _LINE_COLOR, False, True, _TOOLTIP)
            self._line.set_line_width(2)
            self._line.position_changed.connect(self._follow_line)

    def detach(self) -> None:
        if self._has_line():
            shiboken6.delete(self._line)
        self._line = None

    def _has_line(self) -> bool:
        return self._line is not None and shiboken6.isValid(self._line)

    def _follow_line(self, time: float) -> None:
        if not self._busy:
            self._busy = True
            self._inspector.show_time(time)
            self._busy = False

    def _follow_inspector(self, time: float) -> None:
        if self._has_line() and not self._busy:
            self._busy = True
            self._line.set_position(time)
            self._busy = False
