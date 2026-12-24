"""What is plotted of an event, and how it gets into a plot panel."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication

from sciqlop_conjunctions import plot_panels
from sciqlop_conjunctions.model import ConjunctionError
from sciqlop_conjunctions.places import Place
from sciqlop_conjunctions.quicklook import PRODUCTS, UNITS, Row, data, quicklook, unknown

T = datetime(2022, 3, 8, tzinfo=timezone.utc).timestamp()
DAY = 86400.0
COVERS = plot_panels._covers


def place(body, distance=1.0, delay=0.0):
    return Place(body, T + delay, 0.0, 0.0, distance)


def everything(product, start, stop):
    return True


def test_each_quantity_has_a_row_per_spacecraft_in_the_order_of_the_event():
    rows = quicklook([place("Earth"), place("Solar Orbiter", 0.5)], T, T + DAY, everything)
    assert [(r.body, r.quantity) for r in rows] == [
        ("Earth", "B"), ("Solar Orbiter", "B"), ("Earth", "V"), ("Solar Orbiter", "V"), ("Earth", "N"), ("Solar Orbiter", "N")]
    assert rows[1].products == ("SOLO_L2_MAG-RTN-NORMAL-1-MINUTE/B_RTN",) and rows[1].unit == "nT"
    assert all(r.delay == 0 for r in rows)


def test_a_partner_that_sees_the_plasma_later_is_shifted():
    rows = quicklook([place("Parker Solar Probe", 0.1), place("Solar Orbiter", 1.0, 3.8 * DAY)], T, T + DAY, everything)
    assert {r.body: r.delay for r in rows} == {"Parker Solar Probe": 0, "Solar Orbiter": pytest.approx(3.8 * DAY)}


def test_the_shift_is_in_whole_minutes_to_be_readable():
    rows = quicklook([place("Earth"), place("Solar Orbiter", 0.5, 7234.88)], T, T + DAY, everything)
    assert rows[1].delay == 7260


def test_the_products_must_cover_the_time_the_spacecraft_sees_the_event():
    asked = []

    def covers(product, start, stop):
        asked.append((product, start, stop))
        return product.startswith("OMNI_COHO1HR")
    rows = quicklook([place("Earth"), place("Solar Orbiter", 0.5, -DAY)], T, T + DAY, covers)
    assert [r.body for r in rows] == ["Earth"] * 3 and all("COHO1HR" in p for r in rows for p in r.products)
    assert {(start, stop) for product, start, stop in asked if product.startswith("SOLO")} == {(T - DAY, T)}
    assert unknown([place("Earth"), place("Solar Orbiter", 0.5, -DAY)], rows) == ["solar wind data for Solar Orbiter"]


@pytest.mark.parametrize("distance, dataset", [(0.1, "SPI"), (0.6, "COHO1HR")])
def test_parkers_wind_comes_from_its_own_instrument_only_close_to_the_sun(distance, dataset):
    rows = quicklook([place("Parker Solar Probe", distance)], T, T + DAY, everything)
    assert all(dataset in r.products[0] for r in rows if r.quantity != "B")


@pytest.mark.parametrize("body, dataset", [("Earth", "COHO1HR"), ("Stereo-A", "COHO1HR"), ("Helios1", "COHO1HR"), ("ACE", "H2")])
def test_an_event_of_several_months_is_plotted_from_hourly_data(body, dataset):
    long = quicklook([place(body)], T, T + 90 * DAY, everything)
    short = quicklook([place(body)], T, T + 5 * DAY, everything)
    assert len(long) == 3 and all(dataset in r.products[0] for r in long)
    assert not any(dataset in r.products[0] for r in short)


def test_a_spacecraft_without_known_products_has_no_row():
    seen = [place("JUICE"), place("Earth")]
    rows = quicklook(seen, T, T + DAY, everything)
    assert {r.body for r in rows} == {"Earth"} and unknown(seen, rows) == ["solar wind data for JUICE"]


def test_the_same_event_is_not_plotted_twice(panels, monkeypatch):
    raised = []
    monkeypatch.setattr(plot_panels, "_bring_forward", raised.append)
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    seen = [place("Earth"), place("JUICE")]
    first = plot_panels.show_data("x", seen, start, stop)
    assert plot_panels.show_data("x", seen, start, stop) == first and len(panels) == 1 and raised == ["x"]
    plot_panels.show_data("x", [place("Earth"), place("ACE")], start, stop)
    assert len(panels) == 2, "another event"
    panels.clear()
    plot_panels.show_data("x", seen, start, stop)
    assert len(panels) == 1, "it was closed"


class FakePlot:
    def __init__(self):
        self.said = []
        self.overlay = SimpleNamespace(show=lambda text, **_: self.said.append(text), clear=lambda: self.said.append(""))

    def set_axis_label(self, axis, label, unit=None):
        self.label = axis, label, unit


class FakePanel:
    zoom_limit_seconds = 86400.0

    def __init__(self, name):
        self.name, self.plots, self.graphs, self.unfolded, self.layers = name, [], [], [], []

    def add_layer(self, marks, scope):
        assert self.plots and scope == "panel"
        self.layers.append(marks)

    def plot_function(self, f, name, labels, colors):
        self.plots.append(FakePlot())
        self.graphs.append(SimpleNamespace(data=f, name=name, labels=labels, colors=[c.name() for c in colors]))
        return self.plots[-1], self.graph(name)

    def graph(self, name):
        return SimpleNamespace(_impl=SimpleNamespace(set_legend_expanded=lambda on: self.unfolded.append((name, on))))


@pytest.fixture
def panels(qapp, monkeypatch):
    from SciQLop.user_api import plot
    made = []
    monkeypatch.setattr(plot_panels, "_opened", {})
    monkeypatch.setattr(plot_panels, "names", lambda: [p.name for p in made])
    monkeypatch.setattr(plot, "create_plot_panel", lambda name=None: made.append(FakePanel(name)) or made[-1])
    monkeypatch.setattr(plot_panels, "_covers", everything)
    return made


def test_the_rows_become_plots_with_the_names_on_the_axes(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + 2 * DAY))
    missing = plot_panels.show_data("Earth - Solar Orbiter", [place("Earth"), place("Solar Orbiter", 0.5, DAY), place("JUICE")], start, stop)
    panel, = panels
    assert panel.name == "Earth - Solar Orbiter" and missing == ["solar wind data for JUICE"]
    assert [p.label for p in panel.plots[:2]] == [("y", "Earth\nB GSE", "nT"), ("y", "Solar Orbiter\nB RTN", "nT")]
    assert [g.name for g in panel.graphs[:2]] == ["B GSE", "B RTN, 24.0 h later"]
    assert panel.plots[2].label[1] == "Earth\nV"
    (event,), = (marks(0.0, 1.0) for marks in panel.layers)
    assert (event.start, event.stop) == (T, T + 2 * DAY)
    assert panel.time_range.start() < T and panel.zoom_limit_seconds > 2 * DAY


def test_a_vector_is_drawn_with_its_length(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    plot_panels.show_data("x", [place("Earth"), place("Solar Orbiter", 0.5)], start, stop)
    earth, solo, flow, velocity, density, _ = panels[0].graphs
    assert earth.labels == ["|B|", "B_X", "B_Y", "B_Z"] and solo.labels == ["|B|", "B_R", "B_T", "B_N"]
    assert velocity.labels == ["|V|", "V_R", "V_T", "V_N"] and flow.labels == ["V"] and density.labels == ["N"]
    assert solo.colors == ["#7f7f7f", "#1f77b4", "#ff7f0e", "#2ca02c"] and density.colors == ["#1f77b4"]


def test_the_legend_of_a_vector_tells_which_color_is_which_component(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    plot_panels.show_data("x", [place("Solar Orbiter", 0.5)], start, stop)
    assert ("B RTN", True) in panels[0].unfolded


def test_a_sciqlopplots_that_cannot_unfold_a_legend_still_plots(panels, monkeypatch):
    monkeypatch.setattr(FakePanel, "graph", lambda self, name: SimpleNamespace(_impl=object()))
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    plot_panels.show_data("x", [place("Solar Orbiter", 0.5)], start, stop)
    assert panels[0].plots


def test_the_data_is_the_one_when_the_partner_sees_the_event():
    field = quicklook([place("Earth"), place("Solar Orbiter", 0.5, DAY)], T, T + DAY, everything)[1]
    asked = []

    def fetch(product, start, stop):
        asked.append((product, start, stop))
        return np.array([start, stop]), np.array([[3.0, 4.0, 0.0], [np.nan, 1.0, 1.0]])
    times, values = data(field, T, T + 100, fetch)
    assert asked == [("SOLO_L2_MAG-RTN-NORMAL-1-MINUTE/B_RTN", T + DAY, T + DAY + 100)] and list(times) == [T, T + 100]
    assert list(values[0]) == [5, 3, 4, 0] and np.isnan(values[1, 0]) and values[1, 2] == 1


def test_components_in_several_products_make_one_vector():
    field = quicklook([place("Earth")], T, T + DAY, everything)[0]
    found = {"BX_GSE": 1.0, "BY_GSE": 2.0, "BZ_GSE": -2.0}
    times, values = data(field, T, T + 100, lambda product, *_: (np.array([T]), np.array([[found[product.split("/")[1]]]])))
    assert values.tolist() == [[3, 1, 2, -2]]
    assert data(field, T, T + 100, lambda product, *_: None if "BY" in product else (np.array([T]), np.array([[1.0]]))) is None


def test_a_scalar_is_drawn_as_it_is():
    density = quicklook([place("Earth")], T, T + DAY, everything)[2]
    assert data(density, T, T + 100, lambda *_: (np.array([T]), np.array([[7.0]])))[1].tolist() == [[7]]


def test_quantities_that_end_before_the_others_are_named():
    rows = quicklook([place("ACE")], T, T + DAY, lambda product, *_: "SWE" not in product)
    assert [r.quantity for r in rows] == ["B"] and unknown([place("ACE")], rows) == ["speed and density for ACE"]


def test_without_the_products_of_cdaweb_no_spacecraft_is_blamed(panels, monkeypatch):
    import speasy
    monkeypatch.setattr(speasy.inventories, "flat_inventories", SimpleNamespace(cda=SimpleNamespace(parameters={})))
    monkeypatch.setattr(plot_panels, "_covers", COVERS)
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    with pytest.raises(ConjunctionError, match="CDAWeb"):
        plot_panels.show_data("x", [place("Earth")], start, stop)
    assert panels == []


def test_nothing_to_plot_opens_no_panel(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    assert plot_panels.show_data("x", [place("JUICE")], start, stop) == ["solar wind data for JUICE"] and panels == []


def test_a_product_covers_the_times_of_its_archive(monkeypatch):
    import speasy
    index = SimpleNamespace(start_date="2022-01-01T00:00:00Z", stop_date="2022-06-01T00:00:00.500Z")
    monkeypatch.setattr(speasy.inventories, "flat_inventories", SimpleNamespace(cda=SimpleNamespace(parameters={"SET/B": index})))
    assert plot_panels._covers("SET/B", T, T + DAY)
    assert not plot_panels._covers("SET/B", T - 400 * DAY, T - 399 * DAY) and not plot_panels._covers("SET/B", T + 400 * DAY, T + 401 * DAY)
    assert not plot_panels._covers("other", T, T + DAY)


@pytest.mark.live
def test_every_product_exists():
    import speasy
    known = speasy.inventories.flat_inventories.cda.parameters
    wanted = {p for sources in PRODUCTS.values() for its in sources.values() for s in its for p in s.products}
    assert [p for p in wanted if p not in known] == []


_MEASURED_ON = {"Stereo-B": "2010-09-27", "Helios1": "1976-03-01", "Helios2": "1976-03-01", "ULYSSES": "2000-09-27", "Voyager_1": "1979-01-01",
                "Voyager_2": "1979-01-01", "Pioneer10": "1975-01-01", "Pioneer11": "1975-01-01", "Solar Orbiter": "2022-03-08"}


@pytest.mark.live
def test_real_products_have_the_components_expected_and_no_fill_value():
    """Stereo-A has fill values that its files do not declare."""
    def check(row):
        start = datetime.fromisoformat(_MEASURED_ON.get(row.body, "2020-09-27")).replace(tzinfo=timezone.utc).timestamp()
        found = data(row, start, start + DAY)
        return row, found is not None and (found[1].shape[1] == len(row.labels) and not np.nanmax(np.abs(found[1]), initial=0) > 1e4)
    every = [Row(body, quantity, s.products, 0.0) for body, its in PRODUCTS.items() for quantity in UNITS for s in its[quantity]]
    with ThreadPoolExecutor(6) as pool:
        assert [row for row, good in pool.map(check, every) if not good] == []


@pytest.fixture
def plotted(panels, monkeypatch):
    """The first plot of the Earth, and what its data gives."""
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    answer = SimpleNamespace(gives=None)

    def data(row, start, stop):
        if isinstance(answer.gives, Exception):
            raise answer.gives
        return answer.gives
    monkeypatch.setattr(plot_panels, "data", data)
    plot_panels.show_data("x", [place("Earth")], start, stop)

    def ask():
        found = panels[0].graphs[0].data(T, T + DAY)
        QCoreApplication.processEvents()
        return found
    answer.ask = ask
    answer.said, answer.note = panels[0].plots[0].said, SimpleNamespace(text="")
    monkeypatch.setattr(plot_panels, "_note", lambda plot: answer.note)
    return answer


def test_an_empty_plot_says_that_nothing_was_measured(plotted):
    assert plotted.ask() is None and plotted.note.text == "No data at this time"
    plotted.gives = np.array([T]), np.array([[np.nan] * 4])
    plotted.ask()
    assert plotted.note.text == "No data at this time" and not any(plotted.said)  # that is no problem to warn about


def test_an_empty_plot_says_when_cdaweb_does_not_answer(plotted):
    from speasy.core.exceptions import HostDown
    plotted.gives = HostDown("cdaweb.gsfc.nasa.gov did not answer a recent request")
    assert plotted.ask() is None
    assert plotted.said == ["CDAWeb does not answer. Move the plot to try again."] and not plotted.note.text


def test_a_plot_with_data_says_nothing_even_after_a_gap(plotted):
    data = np.array([T]), np.array([[1.0, 1.0, 0.0, 0.0]])
    plotted.gives = data
    assert plotted.ask() is data and not any(plotted.said) and not plotted.note.text
    plotted.gives = None
    plotted.ask()
    plotted.gives = OSError("disk full")
    plotted.ask()
    assert "disk full" in plotted.said[-1] and not plotted.note.text
    plotted.gives = data
    assert plotted.ask() is data and plotted.said[-1] == "" and not plotted.note.text


def test_cdaweb_down_since_the_start_is_said_in_words(monkeypatch):
    import speasy
    monkeypatch.setattr(speasy.inventories, "flat_inventories", SimpleNamespace())  # Speasy adds a provider when it starts
    with pytest.raises(ConjunctionError, match="CDAWeb.*Look up the wind"):
        COVERS("X/Y", T, T + DAY)
