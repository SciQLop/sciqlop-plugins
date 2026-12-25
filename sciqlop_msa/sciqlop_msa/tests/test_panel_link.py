"""The line in a panel that shows, and moves, the spectrum of the Fit Inspector."""
import numpy as np
import pytest
from PySide6.QtCore import QObject, QPoint, Signal
from PySide6.QtWidgets import QApplication

from sciqlop_msa import panel_link


class Inspector(QObject):
    record_shown = Signal(float)

    def __init__(self):
        super().__init__()
        self.asked = []

    def show_time(self, time):
        self.asked.append(time)
        self.record_shown.emit(round(time, -2))  # the closest record


@pytest.fixture
def panel():
    from SciQLopPlots import SciQLopMultiPlotPanel

    QApplication.instance() or QApplication([])
    if not hasattr(SciQLopMultiPlotPanel, "vertical_line"):
        pytest.skip("the line needs SciQLop 0.15")
    widget = SciQLopMultiPlotPanel()
    widget.line(np.array([0.0, 1000.0]), np.array([0.0, 1.0]))
    yield widget
    widget.close()


@pytest.fixture
def linked(panel):
    inspector = Inspector()
    link = panel_link.PanelLink(inspector)
    link.attach(panel, 300.0)
    return inspector, link


def test_the_line_follows_the_record_shown(linked):
    inspector, link = linked
    inspector.record_shown.emit(500.0)

    assert link.position == 500.0 and inspector.asked == []


def test_dragging_the_line_moves_the_inspector_and_the_line_stays_under_the_mouse(linked):
    inspector, link = linked

    link._line.set_position(642.0)

    assert inspector.asked == [642.0] and link.position == 642.0


def test_there_is_one_line_and_it_goes_away(panel, linked):
    inspector, link = linked
    first = link._line

    link.attach(panel, 700.0)
    assert link.position == 700.0 and link._line is not first

    link.detach()
    inspector.record_shown.emit(500.0)
    assert link.position is None


def test_a_closed_panel_is_forgotten(panel, linked):
    import shiboken6

    inspector, link = linked
    shiboken6.delete(link._line)

    inspector.record_shown.emit(500.0)
    assert link.position is None


class PlotWidget:
    def __init__(self, left, key):
        self._left, self._key = left, key

    def mapFromGlobal(self, point):
        return QPoint(point.x() - self._left, point.y())

    def rect(self):
        from PySide6.QtCore import QRect
        return QRect(0, 0, 100, 100)

    def key_at_pixel(self, x):
        return self._key + x


class Center(tuple):
    def center(self):
        return 50.0


def _panel_of(*widgets):
    from types import SimpleNamespace
    return SimpleNamespace(plots=[SimpleNamespace(_impl=w) for w in widgets], time_range=Center())


def test_the_time_is_the_one_under_the_mouse():
    panel = _panel_of(PlotWidget(0, 1000.0), PlotWidget(200, 5000.0))

    assert panel_link.time_at(panel, QPoint(230, 10)) == 5030.0


@pytest.mark.parametrize("widget", [PlotWidget(0, float("nan")), object()])
def test_away_from_the_data_the_time_is_the_middle_of_the_panel(widget):
    assert panel_link.time_at(_panel_of(widget), QPoint(10, 10)) == 50.0


def _plot_of(*paths):
    from types import SimpleNamespace
    graphs = [SimpleNamespace(_impl=SimpleNamespace(property=lambda name, path=path: path)) for path in paths]
    return SimpleNamespace(_impl=PlotWidget(0, 0.0), graphs=graphs)


@pytest.mark.parametrize("paths, species", [
    (["speasy//archive//BepiColombo//MSA//tof//diff_dir_en_flux_alphas"], "alphas"),
    (["msa//moments_fit//heavies//T_c_errors", "msa//moments_fit//heavies//T_eff_errors"], "heavies"),
    (["msa//moments_fit//h_plus//density", "msa//moments_fit//alphas//density"], None),
    (["speasy//amda//total_field"], None),
    ([None], None),
    ([], None),
])
def test_the_ions_are_those_of_the_plot_under_the_mouse(paths, species):
    from types import SimpleNamespace
    panel = SimpleNamespace(plots=[_plot_of(*paths)], time_range=Center())

    assert panel_link.species_at(panel, QPoint(10, 10)) == species
    assert panel_link.species_at(panel, QPoint(900, 10)) is None
