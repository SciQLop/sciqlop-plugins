"""The two plots of the Fit Inspector: what MSA measured with a model over it, and how far apart they are."""
import numpy as np
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QPalette, QResizeEvent
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .moments_errors import bounds, measurement_sigma
from .moments_fit import flux_to_phase_space_density
from .moments_inspect import MODEL_LABELS, DayRanges, RecordView, measured_over_model, model_curves

QUANTITIES = {"Flux": "flux", "Phase-space density": "f"}
_Y_LABELS = {"flux": "Flux (cm⁻² s⁻¹ sr⁻¹)", "f": "f (s³ m⁻⁶)"}
# Where a spectrum leaves room: at low energy it has little flux, and a flat top in phase-space density.
_LEGEND_CORNERS = {"flux": Qt.AlignLeft | Qt.AlignTop, "f": Qt.AlignLeft | Qt.AlignBottom}

# Mid tones, readable on a light and on a dark background.
_GREY = QColor("#8b93a1")
_CURVES = {"total": ("Model", QColor("#e11d48")), "core": ("Core", QColor("#3b82f6")),
           "warm": ("Warm", QColor("#16a34a")), "hot": ("Hot", QColor("#d97706")),
           "background": ("Background", QColor("#a855f7")), "floor": ("Noise floor", _GREY)}
# A single ion over the faintest background, with its error bar.
_RATIOS_SHOWN = (1 / 30, 30.0)
_LABELS_DRAWN_AFTER = 150  # ms
# Below this height the legend would cover the points.
_HEIGHT_WITH_LEGEND = 380


def _log_plot(y_label: str):
    from SciQLopPlots import SciQLopPlot

    plot = SciQLopPlot()
    for axis, label in ((plot.x_axis(), "Kinetic energy (eV)"), (plot.y_axis(), y_label)):
        axis.set_log(True)
        axis.set_label(label)
        _set_if_possible(axis, "set_number_format", "e", 0)
    return plot


def _set_if_possible(thing, setter: str, *values) -> None:
    """SciQLop 0.13 and 0.14 lack most of what sets the look of a curve and of an axis."""
    if hasattr(thing, setter):
        getattr(thing, setter)(*values)


def _where(mask: np.ndarray, values: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(np.where(mask & (values > 0), values, np.nan))


def _with_bounds(values: np.ndarray, flux: np.ndarray) -> np.ndarray:
    """Columns: the points, then the two ends of their error bars."""
    return np.stack([values, *bounds(values, measurement_sigma(flux))], axis=1)


def _points(plot, energy: np.ndarray, label: str, color: QColor, marker):
    nan = np.full(len(energy), np.nan)
    if not hasattr(plot, "error_bars"):  # SciQLop 0.15
        return plot.scatter(energy, nan, [label], [color], marker)
    graph = plot.error_bars(energy, nan, nan, name=label, color=color, cap_width=4.0)
    graph.set_column_marker_shape(0, marker)
    return graph


def _has_values(graph) -> bool:
    return bool(np.isfinite(np.asarray(graph.data()[1])).any())


class FitPlots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.spectrum_plot, self.ratio_plot = _log_plot(_Y_LABELS["flux"]), _log_plot("Data / model")
        self.graphs = {}
        self._quantity, self._ranges, self._shown = "flux", None, None
        self._lay_out()
        self._place_legend()
        self._follow_theme()

    def _lay_out(self) -> None:
        from SciQLopPlots import SciQLopMultiPlotPanel

        # It gives both plots the same energies, one above the other.
        self._panel = SciQLopMultiPlotPanel(synchronize_x=True, synchronize_time=False)
        for plot, height in ((self.spectrum_plot, 5), (self.ratio_plot, 2)):
            self._panel.add_plot(plot)
            if hasattr(self._panel, "set_plot_stretch"):  # SciQLop 0.14
                self._panel.set_plot_stretch(plot, height)
        self.spectrum_plot.x_axis().set_label("")
        self.spectrum_plot.x_axis().set_tick_labels_visible(False)
        self.ratio_plot.legend().set_visible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._panel)

    @property
    def curves(self) -> list:
        return [g for name, g in self.graphs.items() if name not in self.points]

    @property
    def points(self) -> dict:
        return {name: g for name, g in self.graphs.items() if name.endswith(("used", "dropped"))}

    @property
    def used_points(self) -> list:
        return [g for name, g in self.points.items() if name.endswith("used")]

    def set_quantity(self, quantity: str) -> None:
        self._quantity = quantity
        self.spectrum_plot.y_axis().set_label(_Y_LABELS[quantity])
        self._place_legend()
        if self._ranges:
            self._set_spectrum_range()
        if self._shown:
            self.show_record(*self._shown)

    def set_ranges(self, ranges: DayRanges) -> None:
        """The same for a whole day: records compare, and a zoom survives stepping through them."""
        self._ranges = ranges
        for plot in (self.spectrum_plot, self.ratio_plot):
            plot.x_axis().set_range(*ranges.energy)
        self.ratio_plot.y_axis().set_range(*_RATIOS_SHOWN)
        self._set_spectrum_range()

    def _set_spectrum_range(self) -> None:
        self.spectrum_plot.y_axis().set_range(*getattr(self._ranges, self._quantity))
        QTimer.singleShot(_LABELS_DRAWN_AFTER, self, self._align)

    def _align(self) -> None:
        """The panel aligns its plots as soon as a scale changes, before the new labels have their width.
        It does it again when a plot is resized."""
        size = self.ratio_plot.size()
        QCoreApplication.sendEvent(self.ratio_plot, QResizeEvent(size, size))

    def show_record(self, view: RecordView, A: float, candidate: int = 0) -> None:
        if not self.graphs:
            self._create_graphs(view.energy)
        self._shown = (view, A, candidate)
        self._show_points("", view, view.flux if self._quantity == "flux" else view.f_obs)
        self._show_points("ratio_", view, measured_over_model(view, A, candidate))
        self._show_curves(view, A, candidate)
        self._list_in_legend()

    def _show_points(self, prefix: str, view: RecordView, values: np.ndarray) -> None:
        for name, mask in (("used", view.used), ("dropped", ~view.used)):
            points = _where(mask, values)
            self._set(prefix + name, view.energy, _with_bounds(points, view.flux) if self._has_bars else points)

    def _show_curves(self, view: RecordView, A: float, candidate: int) -> None:
        energy, curves = model_curves(view, A, candidate)
        f_per_flux = flux_to_phase_space_density(energy, 1.0, A, 1)
        if "background" not in curves:
            curves["floor"] = view.level_flux * f_per_flux
        unit = f_per_flux if self._quantity == "flux" else 1.0
        for name in _CURVES:
            self._set(name, energy, curves.get(name, np.full(len(energy), np.nan)) / unit)
        self._set("one", energy, np.ones(len(energy)))
        if view.candidates:
            self.graphs["total"].set_name(MODEL_LABELS[view.candidates[candidate].model])

    def clear(self) -> None:
        self._shown = None
        for name in self.graphs:
            columns = (3,) if name in self.points and self._has_bars else ()
            self._set(name, np.array([1.0, 2.0]), np.full((2, *columns), np.nan))

    @property
    def _has_bars(self) -> bool:
        return hasattr(self.spectrum_plot, "error_bars")

    def _set(self, name: str, energy: np.ndarray, values: np.ndarray) -> None:
        self.graphs[name].set_data(energy, np.ascontiguousarray(values))

    def _list_in_legend(self) -> None:
        """Only what is drawn, always in the same order: a curve that comes back would go last."""
        in_order = [self.graphs[name] for name in ("used", "dropped", *_CURVES)]
        graphs = [g for g in in_order if hasattr(g, "set_in_legend")]  # SciQLop 0.15
        for graph in graphs:
            graph.set_in_legend(False)
        for graph in filter(_has_values, graphs):
            graph.set_in_legend(True)

    def _create_graphs(self, energy: np.ndarray) -> None:
        nan = np.full(len(energy), np.nan)
        for name, (label, color) in reversed(_CURVES.items()):  # the model over its populations
            self.graphs[name] = self.spectrum_plot.line(energy, nan, [label], [color])
        self.graphs["one"] = self.ratio_plot.line(energy, nan, ["Model"], [_CURVES["total"][1]])
        for curve in self.curves:
            _set_if_possible(curve, "set_gap_threshold", 0)
            _set_if_possible(curve, "set_line_width", 2)
        _set_if_possible(self.graphs["total"], "set_line_width", 3)
        self._create_points(energy)

    def _create_points(self, energy: np.ndarray) -> None:
        from SciQLopPlots import GraphMarkerShape

        text = self.palette().color(QPalette.Text)
        for prefix, plot in (("", self.spectrum_plot), ("ratio_", self.ratio_plot)):
            self.graphs[f"{prefix}used"] = _points(plot, energy, "Used by the fit", text, GraphMarkerShape.FilledCircle)
            self.graphs[f"{prefix}dropped"] = _points(plot, energy, "Below the noise floor", _GREY,
                                                      GraphMarkerShape.Circle)

    def _place_legend(self) -> None:
        legend = self.spectrum_plot.legend()
        if hasattr(legend, "set_alignment"):  # SciQLop 0.15
            legend.set_alignment(_LEGEND_CORNERS[self._quantity])

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.spectrum_plot.legend().set_visible(self.height() >= _HEIGHT_WITH_LEGEND)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            self._follow_theme()

    def _follow_theme(self) -> None:
        from SciQLopPlots import SciQLopTheme

        palette = self.palette()
        dark = palette.color(QPalette.Window).lightnessF() < 0.5
        for plot in (self.spectrum_plot, self.ratio_plot):
            theme = SciQLopTheme.dark() if dark else SciQLopTheme.light()  # no parent: the plot takes ownership
            theme.set_background(palette.color(QPalette.Base))
            theme.set_foreground(palette.color(QPalette.Text))
            plot.set_theme(theme)
        for graph in self.used_points:
            graph.set_colors([palette.color(QPalette.Text)] * (3 if self._has_bars else 1))
        for plot in (self.spectrum_plot, self.ratio_plot):
            # After the redraw set_theme asked for, which leaves the points in their previous colour.
            QTimer.singleShot(0, plot, plot.replot)
