"""The two plots of the Fit Inspector: what MSA measured, and how the models follow it."""
import numpy as np
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .moments_inspect import BEST_CURVE_LABELS, CANDIDATE_MODELS, MODEL_LABELS, DayRanges, RecordView, best_curves, \
    candidate_totals

# Mid tones, readable on a light and on a dark background.
_DROPPED, _FLOOR, _OTHER = QColor("#9ca3af"), QColor("#dc2626"), QColor("#9ca3af")
_BEST_COLORS = {"core": QColor("#3b82f6"), "warm": QColor("#16a34a"), "hot": QColor("#f97316"),
                "background": QColor("#a855f7"), "total": QColor("#ef4444")}
# Below this height the legends would cover the points.
_HEIGHT_WITH_LEGENDS = 450


def _log_plot(y_label: str, legend_corner, legend_columns: int):
    from SciQLopPlots import SciQLopPlot

    plot = SciQLopPlot()
    for axis, label in ((plot.x_axis(), "Kinetic energy (eV)"), (plot.y_axis(), y_label)):
        axis.set_log(True)
        axis.set_label(label)
    _place_legend(plot.legend(), legend_corner, legend_columns)
    return plot


def _place_legend(legend, corner, columns: int) -> None:
    if hasattr(legend, "set_columns"):  # SciQLop 0.15
        legend.set_alignment(corner)
        legend.set_columns(columns)


def _set_if_possible(graph, setter: str, value) -> None:
    """SciQLop 0.13 and 0.14 have neither the width of a line nor, for 0.13, its gaps."""
    if hasattr(graph, setter):
        getattr(graph, setter)(value)


def _where(mask: np.ndarray, values: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(np.where(mask & (values > 0), values, np.nan))


class FitPlots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        # The legends sit where a spectrum leaves room: it has little flux, and a flat top, at low energy.
        self.flux_plot = _log_plot("Flux (cm⁻² s⁻¹ sr⁻¹)", Qt.AlignLeft | Qt.AlignTop, 1)
        self.psd_plot = _log_plot("f (s³ m⁻⁶)", Qt.AlignLeft | Qt.AlignBottom, 2)
        self._graphs = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.flux_plot, stretch=2)
        layout.addWidget(self.psd_plot, stretch=3)
        self._follow_theme()

    @property
    def curves(self) -> list:
        return [g for name, g in self._graphs.items() if name not in ("flux_used", "flux_dropped", "f_used", "f_dropped")]

    @property
    def used_points(self) -> list:
        return [self._graphs[name] for name in ("flux_used", "f_used") if name in self._graphs]

    def set_ranges(self, ranges: DayRanges) -> None:
        """The same for a whole day: records compare, and a zoom survives stepping through them."""
        for plot, y_range in ((self.flux_plot, ranges.flux), (self.psd_plot, ranges.f)):
            plot.x_axis().set_range(*ranges.energy)
            plot.y_axis().set_range(*y_range)

    def show_record(self, view: RecordView, A: float) -> None:
        if not self._graphs:
            self._create_graphs(view.energy)
        best, others = best_curves(view, A), candidate_totals(view, A)
        if view.candidates:
            others[:, CANDIDATE_MODELS.index(view.candidates[0].model)] = np.nan
        self._set("flux_used", view.energy, _where(view.used, view.flux))
        self._set("flux_dropped", view.energy, _where(~view.used, view.flux))
        self._set("floor", view.energy, np.full(len(view.energy), view.level_flux))
        self._set("f_used", view.energy, _where(view.used, view.f_obs))
        self._set("f_dropped", view.energy, _where(~view.used, view.f_obs))
        self._set("others", view.energy, others)
        for column, name in enumerate(BEST_CURVE_LABELS):
            self._set(name, view.energy, best[:, column])

    def clear(self) -> None:
        for name, graph in self._graphs.items():
            energy = np.array([1.0, 2.0])
            shape = (2, len(CANDIDATE_MODELS)) if name == "others" else 2
            graph.set_data(energy, np.full(shape, np.nan))

    def _set(self, name: str, energy: np.ndarray, values: np.ndarray) -> None:
        self._graphs[name].set_data(energy, np.ascontiguousarray(values))

    def _create_graphs(self, energy: np.ndarray) -> None:
        from SciQLopPlots import GraphMarkerShape

        nan = np.full(len(energy), np.nan)
        text = self.palette().color(QPalette.Text)
        for prefix, plot in (("flux", self.flux_plot), ("f", self.psd_plot)):
            self._graphs[f"{prefix}_used"] = plot.scatter(energy, nan, ["Used by the fit"], [text],
                                                          GraphMarkerShape.FilledCircle)
            self._graphs[f"{prefix}_dropped"] = plot.scatter(energy, nan, ["Below the noise floor"], [_DROPPED],
                                                             GraphMarkerShape.Circle)
        self._graphs["floor"] = self.flux_plot.line(energy, nan, ["Noise floor, or fitted background"], [_FLOOR])
        self._create_model_graphs(energy, nan)
        for curve in self.curves:
            _set_if_possible(curve, "set_gap_threshold", 0)

    def _create_model_graphs(self, energy: np.ndarray, nan: np.ndarray) -> None:
        columns = np.full((len(energy), len(CANDIDATE_MODELS)), np.nan)
        self._graphs["others"] = self.psd_plot.line(energy, columns, [MODEL_LABELS[m] for m in CANDIDATE_MODELS],
                                                    [_OTHER] * len(CANDIDATE_MODELS))
        self._graphs["others"].set_name("Other models")
        for name in BEST_CURVE_LABELS:
            label = "Best model, their sum" if name == "total" else name.capitalize()
            self._graphs[name] = self.psd_plot.line(energy, nan, [label], [_BEST_COLORS[name]])
        _set_if_possible(self._graphs["total"], "set_line_width", 2)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for plot in (self.flux_plot, self.psd_plot):
            plot.legend().set_visible(self.height() >= _HEIGHT_WITH_LEGENDS)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            self._follow_theme()

    def _follow_theme(self) -> None:
        from SciQLopPlots import SciQLopTheme

        palette = self.palette()
        dark = palette.color(QPalette.Window).lightnessF() < 0.5
        for plot in (self.flux_plot, self.psd_plot):
            theme = SciQLopTheme.dark() if dark else SciQLopTheme.light()  # no parent: the plot takes ownership
            theme.set_background(palette.color(QPalette.Base))
            theme.set_foreground(palette.color(QPalette.Text))
            plot.set_theme(theme)
        for graph in self.used_points:
            graph.set_colors([palette.color(QPalette.Text)])
        for plot in (self.flux_plot, self.psd_plot):
            # After the redraw set_theme asked for, which leaves the points in their previous colour.
            QTimer.singleShot(0, plot, plot.replot)
