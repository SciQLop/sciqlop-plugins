import sys
import time
from types import ModuleType, SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from sciqlop_msa import quicklooks
from sciqlop_msa.flybys import flyby_by_label, flybys
from sciqlop_msa.moments_fit import MODEL_CHOICES, SPECIES_LABELS, SPECIES_MASS_TABLE

VENUS_2 = flyby_by_label("Venus 2 (2021-08-10)")


def _all_curves():
    return [curve for rows in quicklooks.QUICKLOOKS.values() for row in rows for curve in row.curves]


def test_a_species_shows_its_flux_above_its_moments():
    flux, density, temperatures = quicklooks.moment_rows("alphas")

    assert flux.color_range and flux.curves[0].path.endswith("diff_dir_en_flux_alphas")
    assert [c.path for c in density.curves] == ["msa/moments_fit/alphas/density"]
    assert [c.label for c in temperatures.curves] == ["Core", "Hot"]


def test_comparing_models_draws_every_model_in_each_moment_plot():
    flux, *moments = quicklooks.model_rows("h_plus")

    assert flux.color_range and len(moments) == 3
    for row in moments[:2]:
        assert [c.label for c in row.curves] == list(MODEL_CHOICES)
        assert [c.inputs["model"] for c in row.curves] == list(MODEL_CHOICES.values())


def test_a_model_without_a_hot_population_is_not_in_the_hot_plot_and_the_others_keep_their_colour():
    _, density, _, hot = quicklooks.model_rows("h_plus")
    colors = {c.label: c.color for c in density.curves}

    assert [c.inputs["model"] for c in hot.curves] == ["auto", "max_kap", "2max", "2max_kap"]
    assert all(c.color == colors[c.label] for c in hot.curves) and len(set(colors.values())) == len(colors)


def test_every_species_has_its_moments_and_its_comparison():
    names = list(quicklooks.QUICKLOOKS)

    for species in SPECIES_MASS_TABLE:
        assert sum(SPECIES_LABELS[species] in name for name in names) == 2


def test_the_onboard_moments_are_not_offered_they_are_all_zero():
    assert not any(c.path.endswith(("_density", "_velocity", "_pressure")) for c in _all_curves())


def test_every_quicklook_is_in_one_menu_group():
    grouped = [name for names in quicklooks.MENU.values() for name in names]

    assert sorted(grouped) == sorted(quicklooks.QUICKLOOKS)


@pytest.fixture
def plot_api(monkeypatch):
    QApplication.instance() or QApplication([])
    panels = []

    class Impl(QObject):
        data_changed = Signal()
        name = ""

        def __init__(self):
            super().__init__()
            self.error_bars, self.hidden_columns, self.dotted_columns = None, set(), set()

        def set_name(self, name):
            self.name = name

        def set_error_bars(self, column, lower, upper, cap_width):
            self.error_bars = (column, lower, upper)

        def set_column_line_style(self, column, style):
            self.hidden_columns.add(column)

        def set_column_marker_shape(self, column, shape):
            self.dotted_columns.add(column)

    class Graph:
        """Like SciQLop's: no line to style before the first data, which also resets the colour scale,
        and then its range a moment later."""

        def __init__(self, plot):
            self._plot, self._impl = plot, Impl()
            self.lines = []
            self.marker = self.color = None

        def __setattr__(self, name, value):
            styles_nothing = name in ("marker", "color") and not self.lines
            object.__setattr__(self, name, None if styles_nothing else value)

        def receive(self, lines=1):
            if not self.lines:
                self._plot.scales["z"] = "Linear"
                QTimer.singleShot(0, self._impl, lambda: self._plot.ranges.update(z=(0.001, 1.0)))
            self.lines = [None] * lines
            self._impl.data_changed.emit()
            QApplication.processEvents()

    class PlotWithRange:
        def __init__(self):
            self.graphs, self.ranges, self.scales = [], {}, {"z": "Logarithmic"}

        def set_axis_scale(self, axis, scale):
            self.scales[axis] = scale.name

        def set_axis_range(self, axis, lo, hi):
            self.ranges[axis] = (lo, hi)

    class Panel:
        def __init__(self):
            self.time_range, self.zoom_limit_seconds, self.plots, self.paths = None, 86400.0, [], []
            panels.append(self)

        def plot_product(self, path, plot_index=-1, product_inputs=None):
            if plot_index == -1:
                self.plots.append(PlotWithRange())
            self.plots[plot_index].graphs.append(Graph(self.plots[plot_index]))
            self.paths.append((path, product_inputs))
            return self.plots[plot_index], self.plots[plot_index].graphs[-1]

    plot = ModuleType("SciQLop.user_api.plot")
    plot.create_plot_panel = Panel
    plot.TimeRange = lambda a, b: (a, b)
    plot.MarkerShape = SimpleNamespace(FilledCircle="dot")
    plot.ScaleType = SimpleNamespace(Logarithmic=SimpleNamespace(name="Logarithmic"))
    monkeypatch.setitem(sys.modules, "SciQLop.user_api.plot", plot)
    return panels


def test_a_quicklook_opens_on_the_flyby_chosen_even_when_longer_than_the_zoom_limit(plot_api):
    panel = quicklooks.create_quicklook("Fitted moments: H⁺", VENUS_2)

    assert panel.time_range == (VENUS_2.start, VENUS_2.stop)
    assert panel.zoom_limit_seconds >= VENUS_2.stop - VENUS_2.start


def test_a_quicklook_opens_on_the_last_flyby_by_default(plot_api):
    panel = quicklooks.create_quicklook("Fitted moments: H⁺")

    assert panel.time_range == (flybys()[-1].start, flybys()[-1].stop)


def _receive(panel):
    for plot in panel.plots:
        for graph in plot.graphs:
            graph.receive()


def test_curves_are_named_and_dotted_so_that_a_lone_record_shows(plot_api):
    panel = quicklooks.create_quicklook("Compare fit models: H⁺")
    _receive(panel)

    assert len(panel.plots) == 4
    density = panel.plots[1]
    assert [g._impl.name for g in density.graphs] == list(MODEL_CHOICES)
    assert {g.marker for g in density.graphs} == {"dot"}


def test_dots_wait_for_data_when_the_first_answer_is_empty(plot_api, monkeypatch):
    monkeypatch.setattr(quicklooks, "_can_draw_error_bars", lambda: False)
    panel = quicklooks.create_quicklook("Fitted moments: H⁺")
    graph = panel.plots[1].graphs[0]

    graph.receive(lines=0)
    graph.receive(lines=1)

    assert graph.marker == "dot"


def test_spectrograms_have_log_colours_over_a_fixed_range(plot_api):
    panel = quicklooks.create_quicklook("Energy flux")
    _receive(panel)

    assert len(panel.plots) == 4
    assert {p.scales["z"] for p in panel.plots} == {"Logarithmic"}
    assert {p.ranges["z"] for p in panel.plots} == {(1e4, 4e8)}
    assert panel.plots[0].graphs[0]._impl.name == "H⁺ energy flux"


def test_log_colours_come_back_when_sciqlop_applies_those_of_the_file_later(plot_api):
    """SciQLop 0.13 and 0.14 do, a moment after the first data."""
    panel = quicklooks.create_quicklook("Fitted moments: H⁺")
    _receive(panel)
    scales = panel.plots[0].scales
    scales["z"] = "Linear"

    end = time.monotonic() + 2
    while scales["z"] == "Linear" and time.monotonic() < end:
        QApplication.processEvents()

    assert scales["z"] == "Logarithmic"


def test_moments_have_error_bars_where_sciqlop_can_draw_them(plot_api, monkeypatch):
    monkeypatch.setattr(quicklooks, "_can_draw_error_bars", lambda: True)
    panel = quicklooks.create_quicklook("Fitted moments: H⁺")
    _receive(panel)

    density = panel.plots[1].graphs[0]
    assert panel.paths[1][0] == "msa/moments_fit/h_plus/density_errors"
    assert density._impl.error_bars == (0, 1, 2)
    assert density._impl.hidden_columns == {1, 2} and density._impl.dotted_columns == {0}


def test_moments_are_drawn_without_errors_by_an_older_sciqlop(plot_api, monkeypatch):
    monkeypatch.setattr(quicklooks, "_can_draw_error_bars", lambda: False)
    panel = quicklooks.create_quicklook("Fitted moments: H⁺")
    _receive(panel)

    assert panel.paths[1][0] == "msa/moments_fit/h_plus/density"
    assert panel.plots[1].graphs[0].marker == "dot"


def test_a_model_has_the_same_colour_in_every_plot(plot_api):
    panel = quicklooks.create_quicklook("Compare fit models: H⁺")
    _receive(panel)

    density, core, hot = ([g.color for g in plot.graphs] for plot in panel.plots[1:])
    auto, _, _, *two_populations_or_more = density
    assert len(set(density)) == len(MODEL_CHOICES) and core == density
    assert hot == [auto, *two_populations_or_more]


def test_a_style_changed_by_the_user_is_kept(plot_api, monkeypatch):
    monkeypatch.setattr(quicklooks, "_can_draw_error_bars", lambda: False)
    panel = quicklooks.create_quicklook("Fitted moments: H⁺")
    _receive(panel)
    scales, density = panel.plots[0].scales, panel.plots[1].graphs[0]

    scales["z"], density.marker = "Linear", "square"
    _receive(panel)

    assert scales["z"] == "Linear" and density.marker == "square"
