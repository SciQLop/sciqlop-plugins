"""The Fit Inspector with real Qt and SciQLopPlots widgets, and made-up spectra."""
import time
from datetime import date, datetime, timezone
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from sciqlop_msa import fit_inspector, moments_compute, moments_inspect
from sciqlop_msa.flybys import flybys
from sciqlop_msa.moments_fit import FLUX_PER_ION, SPECIES_MASS_TABLE
from sciqlop_msa.moments_errors import bounds, measurement_sigma
from sciqlop_msa.moments_inspect import LoadedDay
from sciqlop_msa.moments_source import DaySpectra
from sciqlop_msa.tests.test_moments_compute import _synthetic_day_spectra

MIDNIGHT = datetime(2025, 1, 8, tzinfo=timezone.utc).timestamp()


def _day(records=4):
    """Records 1 and 3 have no usable point; each fitted one is ten times stronger than the one before."""
    one = _synthetic_day_spectra()
    flux = np.stack([one.flux[i % 2] * 10.0 ** (i // 2) for i in range(records)])
    spectra = DaySpectra(time=MIDNIGHT + 3600.0 * np.arange(records), energy=one.energy, flux=flux)
    with patch("sciqlop_msa.moments_compute.fetch_day", return_value=spectra):
        return LoadedDay(spectra, moments_compute._fit_day_uncached("h_plus", date(2025, 1, 8)), None)


def _spin_until(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timeout"
        QApplication.processEvents()
        time.sleep(0.002)


@pytest.fixture
def requests(monkeypatch):
    asked, day = [], _day()

    def load_day(species, day_asked, model, floor):
        asked.append((species, day_asked, model, floor))
        return day

    monkeypatch.setattr(fit_inspector, "load_day", load_day)
    return asked


@pytest.fixture
def inspector(requests):
    QApplication.instance() or QApplication([])
    widget = fit_inspector.FitInspector()
    widget.resize(1100, 800)
    yield widget
    _spin_until(lambda: not widget.loading)
    widget.close()


@pytest.fixture
def shown(inspector):
    inspector.show()
    _spin_until(lambda: inspector.record is not None)
    return inspector


def _range(axis):
    return axis.range().start(), axis.range().stop()


def test_nothing_is_loaded_until_the_inspector_is_shown(inspector, requests):
    QApplication.processEvents()
    assert requests == []

    inspector.show()
    _spin_until(lambda: inspector.record is not None)
    assert len(requests) == 1


def _show_as(shown, quantity):
    shown.quantity.setCurrentIndex(shown.quantity.findData(quantity))


_QUANTITIES = pytest.mark.parametrize("quantity, measured", [("flux", "flux"), ("f", "f_obs")])


@_QUANTITIES
def test_the_spectrum_shows_every_point_of_the_day(shown, quantity, measured):
    _show_as(shown, quantity)
    low, high = _range(shown.plots.spectrum_plot.y_axis())

    for record in (0, 2):
        values = getattr(shown.view_of(record), measured)
        assert low <= values[values > 0].min() and values.max() <= high


def test_the_scale_stays_still_from_one_record_to_the_next(shown):
    before = _range(shown.plots.spectrum_plot.y_axis())

    shown.next_button.click()

    assert shown.record == 2 and _range(shown.plots.spectrum_plot.y_axis()) == before


def test_both_plots_have_the_same_energies(shown):
    shown.plots.spectrum_plot.x_axis().set_range(20.0, 300.0)
    QApplication.processEvents()

    assert _range(shown.plots.ratio_plot.x_axis()) == pytest.approx((20.0, 300.0))


@_QUANTITIES
def test_the_plots_are_aligned(shown, quantity, measured):
    if not hasattr(shown.plots.ratio_plot, "key_at_pixel"):
        pytest.skip("no way to ask before SciQLop 0.15")
    _show_as(shown, quantity)

    _spin_until(lambda: shown.plots.spectrum_plot.key_at_pixel(400) ==
                pytest.approx(shown.plots.ratio_plot.key_at_pixel(400), rel=1e-6))


@_QUANTITIES
def test_the_models_are_drawn_over_the_points(shown, quantity, measured):
    _show_as(shown, quantity)
    view = shown.view_of(shown.record)
    energy, total = (np.asarray(a).ravel() for a in shown.plots.graphs["total"].data()[:2])

    at_the_points = np.exp(np.interp(np.log(view.energy[view.used]), np.log(energy), np.log(total)))
    np.testing.assert_allclose(at_the_points, getattr(view, measured)[view.used], rtol=0.3)


def _model_drawn(shown):
    name = shown.plots.graphs["total"].name
    return name() if callable(name) else name  # a property before SciQLop 0.15


def test_choosing_a_row_of_the_table_draws_its_model(shown):
    assert shown.table.rowCount() == 2 and shown.table.currentRow() == 0
    best = np.array(shown.plots.graphs["total"].data()[1])

    shown.table.selectRow(1)

    assert _model_drawn(shown) == shown.table.item(1, 0).text()
    assert not np.allclose(shown.plots.graphs["total"].data()[1], best, rtol=1e-3, atol=0)
    shown.next_button.click()
    assert shown.table.currentRow() == 0 and _model_drawn(shown) == shown.table.item(0, 0).text()


def test_the_legend_names_only_what_is_drawn(shown):
    legend = shown.plots.spectrum_plot.legend()
    if not hasattr(legend, "row_labels"):
        pytest.skip("a curve leaves the legend from SciQLop 0.15")

    assert list(legend.row_labels()) == ["Used by the fit", "Below the noise floor", "Maxwellian + kappa", "Core",
                                         "Hot", "Noise floor"]


def test_the_model_is_drawn_over_its_populations(shown):
    drawn = list(shown.plots.graphs)

    assert all(drawn.index(name) < drawn.index("total") for name in ("core", "warm", "hot", "background", "floor"))


def test_curves_are_never_cut_between_two_energies(shown):
    if not hasattr(shown.plots.curves[0], "gap_threshold"):
        pytest.skip("curves are only cut at gaps from SciQLop 0.14")
    assert all(curve.gap_threshold() == 0 for curve in shown.plots.curves)


def test_choosing_another_species_loads_it_and_stays_at_the_same_time(shown, requests):
    shown.next_button.click()

    shown.species.setCurrentIndex(1)
    _spin_until(lambda: not shown.loading)

    assert requests[-1][0] == "alphas" and shown.record == 2


def test_the_last_choice_wins_when_made_during_a_load(inspector, requests, monkeypatch):
    day = _day()

    def slow(species, *rest):
        requests.append((species, *rest))
        time.sleep(0.1)
        return day

    monkeypatch.setattr(fit_inspector, "load_day", slow)
    inspector.show()
    _spin_until(lambda: requests)
    for species in (1, 2, 3):
        inspector.species.setCurrentIndex(species)
    _spin_until(lambda: not inspector.loading)

    assert [r[0] for r in requests] == ["h_plus", "total"]
    assert "All ions" in inspector.status.text()


def test_show_time_goes_to_the_nearest_record_of_that_day(shown, requests):
    shown.show_time(MIDNIGHT + 7000.0)
    _spin_until(lambda: not shown.loading)
    assert shown.record == 2

    shown.show_time(datetime(2030, 5, 4, 12, tzinfo=timezone.utc).timestamp())
    _spin_until(lambda: not shown.loading)
    assert requests[-1][1] == date(2030, 5, 4) and shown.day.currentData() == date(2030, 5, 4)


def test_moving_within_the_day_shown_does_not_load_it_again(shown, requests):
    times = []
    shown.record_shown.connect(times.append)

    shown.show_time(MIDNIGHT + 7000.0)

    assert not shown.loading and len(requests) == 1
    assert shown.record == 2 and times == [MIDNIGHT + 7200.0]


def test_show_time_can_change_the_ions(shown, requests):
    shown.show_time(MIDNIGHT + 7000.0, "alphas")

    assert shown.species.currentData() == "alphas"
    assert len(requests) == 2 and requests[-1][0] == "alphas"


def test_the_day_shown_can_be_exported(shown, monkeypatch, tmp_path):
    names = []

    def ask(parent, title, name, filters):
        names.append(name)
        return str(tmp_path / "out.csv"), filters

    monkeypatch.setattr(fit_inspector.QFileDialog, "getSaveFileName", ask)
    shown.export_button.click()

    assert names == ["msa_h_plus_2025-01-08.csv"]
    assert "2 fits" in shown.status.text() and "02:00:00" in (tmp_path / "out.csv").read_text(encoding="utf-8")


def test_nothing_to_export_before_a_day_is_shown(inspector):
    assert not inspector.export_button.isEnabled()


def test_a_file_that_cannot_be_written_is_said(shown, monkeypatch, tmp_path):
    monkeypatch.setattr(fit_inspector.QFileDialog, "getSaveFileName",
                        lambda *_: (str(tmp_path / "missing" / "out.csv"), ""))
    shown.export_button.click()

    assert "could not be written" in shown.status.text()


def test_the_table_gives_the_errors(shown):
    density = shown.table.item(0, 2).text()

    assert "±" in density


def test_show_time_picks_the_flyby_day_already_in_the_list(shown):
    days = shown.day.count()

    shown.show_time(datetime(2023, 6, 19, 12, tzinfo=timezone.utc).timestamp())

    assert shown.day.count() == days and shown.day.currentText() == "Mercury 3: 2023-06-19"


def test_the_day_shown_first_is_the_closest_approach_of_the_last_flyby(inspector):
    last = flybys()[-1]

    assert inspector.day.currentText() == f"{last.name}: {last.closest_approach}"


def test_a_record_without_a_fit_says_why(shown):
    shown.fitted_only.setChecked(False)
    shown.next_button.click()

    assert shown.record == 1
    assert "needs 6" in shown.status.text()


def test_a_day_that_cannot_be_loaded_clears_the_plots_and_says_why(shown, monkeypatch):
    monkeypatch.setattr(fit_inspector, "load_day", lambda *a: LoadedDay(None, None, "No data that day."))

    shown.species.setCurrentIndex(1)
    _spin_until(lambda: not shown.loading)

    assert shown.status.text() == "No data that day." and shown.record is None
    assert not shown.slider.isEnabled() and shown.table.rowCount() == 0

    shown.fitted_only.setChecked(False)
    assert shown.record is None and shown.status.text() == "No data that day."


def test_the_table_reads_in_words_and_cannot_be_edited(shown):
    texts = [shown.table.item(0, c).text() for c in range(shown.table.columnCount())]

    assert texts[0] == "Maxwellian + kappa" and texts[-1] == "Accepted"
    assert "κ" in " ".join(texts) and "nc=" not in " ".join(texts)
    assert not shown.table.item(0, 0).flags() & Qt.ItemIsEditable


def test_the_plots_follow_a_dark_window(shown):
    dark = QPalette(shown.palette())
    dark.setColor(QPalette.Window, QColor("#101020"))
    dark.setColor(QPalette.Base, QColor("#101020"))
    dark.setColor(QPalette.Text, QColor("#f0f0f0"))

    shown.setPalette(dark)
    QApplication.processEvents()

    assert shown.plots.ratio_plot.theme().background().name() == "#101020"
    assert {color.name() for graph in shown.plots.used_points for color in graph.colors()} == {"#f0f0f0"}


def _needs_error_bars(shown):
    if not hasattr(shown.plots.spectrum_plot, "error_bars"):
        pytest.skip("error bars need SciQLop 0.15")


def test_the_bar_of_a_single_ion_fits_in_the_plots(shown):
    flux = np.array([[FLUX_PER_ION, 100 * FLUX_PER_ION]])
    ranges = moments_inspect.day_ranges(DaySpectra(time=np.zeros(1), energy=np.array([10.0, 100.0]), flux=flux),
                                        "h_plus", "30")
    low, high = bounds(flux, measurement_sigma(flux))

    assert ranges.flux[0] < low.min() and high.max() < ranges.flux[1]


def _check_bars(graph, mask, expected, flux):
    value, low, high = np.asarray(graph.data()[1]).T
    assert (np.isfinite(value) == mask).all()
    np.testing.assert_allclose(value[mask], expected[mask])
    np.testing.assert_allclose((low[mask], high[mask]), bounds(expected[mask], measurement_sigma(flux[mask])))


@_QUANTITIES
def test_every_point_has_its_error_bar(shown, quantity, measured):
    _needs_error_bars(shown)
    _show_as(shown, quantity)
    view, points = shown.view_of(shown.record), shown.plots.points
    ratio = moments_inspect.measured_over_model(view, SPECIES_MASS_TABLE["h_plus"][0])

    for name, mask in (("used", view.used), ("dropped", ~view.used & (view.flux > 0))):
        _check_bars(points[name], mask, getattr(view, measured), view.flux)
        _check_bars(points[f"ratio_{name}"], mask, ratio, view.flux)


def test_a_moment_reads_with_its_error():
    text = moments_inspect.moment_text

    assert text(104.0, 0.05) == "104 ± 5.2"
    assert text(710.0, 0.24) == "710 ± 170"
    assert text(104.0, 0.7) == "104, within a factor 2"
    assert text(104.0, np.inf) == "104, not fixed by the data"


def test_nearest_record_among_those_shown():
    times = np.array([0.0, 10.0, 20.0, 30.0])

    assert moments_inspect.nearest_record([0, 2, 3], times, 11.0) == 1
    assert moments_inspect.nearest_record([], times, 11.0) is None
