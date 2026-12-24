"""What is plotted of an event, and how it gets into a plot panel."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from sciqlop_conjunctions import plot_panels
from sciqlop_conjunctions.model import ConjunctionError
from sciqlop_conjunctions.places import Place
from sciqlop_conjunctions.quicklook import PRODUCTS, quicklook, unknown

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
    def set_axis_label(self, axis, label, unit=None):
        self.label = axis, label, unit


class FakePanel:
    zoom_limit_seconds = 86400.0

    def __init__(self, name):
        self.unfolded = []
        self.name, self.plots, self.drawn, self.colors, self.layers = name, [], [], {}, []

    def add_layer(self, marks, scope):
        assert self.plots and scope == "panel"
        self.layers.append(marks)

    def plot_product(self, product, plot_index=-1, colors=None, **options):
        """A graph has no color to set until its data is there: what is returned can't take one."""
        if plot_index == -1:
            self.plots.append(FakePlot())
        self.drawn.append((product, plot_index, options))
        self.colors[product[-1]] = colors and [c.name() for c in colors]
        return self.plots[plot_index], self.graph(product[-1])

    def graph(self, product):
        return SimpleNamespace(_impl=SimpleNamespace(set_legend_expanded=lambda on: self.unfolded.append((product, on))))


@pytest.fixture
def panels(qapp, monkeypatch):
    from SciQLop.user_api import plot
    made = []
    monkeypatch.setattr(plot_panels, "_opened", {})
    monkeypatch.setattr(plot_panels, "names", lambda: [p.name for p in made])
    monkeypatch.setattr(plot, "create_plot_panel", lambda name=None: made.append(FakePanel(name)) or made[-1])
    monkeypatch.setattr(plot_panels, "_paths", lambda products: {p: ["speasy", "cda", p] for p in products})
    monkeypatch.setattr(plot_panels, "_covers", everything)
    monkeypatch.setattr(plot_panels, "_loaded", lambda paths: True)
    return made


def test_the_rows_become_plots_with_the_names_on_the_axes(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + 2 * DAY))
    missing = plot_panels.show_data("Earth - Solar Orbiter", [place("Earth"), place("Solar Orbiter", 0.5, DAY), place("JUICE")], start, stop)
    panel, = panels
    assert panel.name == "Earth - Solar Orbiter" and missing == ["solar wind data for JUICE"]
    assert [p.label for p in panel.plots[:2]] == [("y", "Earth\nB GSE", "nT"), ("y", "Solar Orbiter\nB RTN", "nT")]
    earth = [d for d in panel.drawn if "BX_GSE" in d[0][2] or "BY_GSE" in d[0][2]]
    assert [index for _, index, _ in earth] == [-1, 0]
    assert all(options == ({"time_offset": DAY} if "SOLO" in path[2] else {}) for path, _, options in panel.drawn)
    assert panel.plots[2].label[1] == "Earth\nV"
    (event,), = (marks(0.0, 1.0) for marks in panel.layers)
    assert (event.start, event.stop) == (T, T + 2 * DAY)
    assert panel.time_range.start() < T and panel.zoom_limit_seconds > 2 * DAY


def test_components_drawn_one_by_one_have_the_colors_of_a_vector(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + 90 * DAY))
    plot_panels.show_data("x", [place("Earth"), place("Stereo-A")], start, stop)
    panel, = panels
    components = [[panel.colors[f"{s}_COHO1HR_MERGED_MAG_PLASMA/{c}"] for c in ("BR", "BT", "BN")] for s in ("OMNI", "STA")]
    assert components == [[["#1f77b4"], ["#ff7f0e"], ["#2ca02c"]]] * 2
    assert panel.colors["OMNI_COHO1HR_MERGED_MAG_PLASMA/V"] is None


def test_the_legend_of_a_vector_tells_which_color_is_which_component(panels):
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    plot_panels.show_data("x", [place("Solar Orbiter", 0.5)], start, stop)
    assert ("SOLO_L2_MAG-RTN-NORMAL-1-MINUTE/B_RTN", True) in panels[0].unfolded


def test_a_sciqlopplots_that_cannot_unfold_a_legend_still_plots(panels, monkeypatch):
    monkeypatch.setattr(FakePanel, "graph", lambda self, product: SimpleNamespace(_impl=object()))
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    plot_panels.show_data("x", [place("Solar Orbiter", 0.5)], start, stop)
    assert panels[0].plots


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


def test_no_empty_panel_is_left_while_sciqlop_loads_its_products(panels, monkeypatch):
    monkeypatch.setattr(plot_panels, "_loaded", lambda paths: False)
    start, stop = (datetime.fromtimestamp(t, tz=timezone.utc) for t in (T, T + DAY))
    with pytest.raises(ConjunctionError, match="still loading"):
        plot_panels.show_data("x", [place("Earth")], start, stop)
    assert panels == []


def test_products_are_loaded_once_all_are_in_the_tree(qapp):
    assert not plot_panels._loaded([["speasy", "cda", "nothing"]]) and plot_panels._loaded([])


def test_paths_are_those_of_the_products_tree(monkeypatch):
    import speasy
    from speasy.core.inventory.indexes import ParameterIndex, SpeasyIndex
    parameter = ParameterIndex(name="B", provider="cda", uid="SET/B", meta={"name": "B"})
    dataset = SpeasyIndex(name="SET", provider="cda", uid="SET", meta={"b": parameter})
    tree = SimpleNamespace(cda=SpeasyIndex(name="cda", provider="cda", uid="cda", meta={"Mission": SimpleNamespace(SET=dataset)}))
    monkeypatch.setattr(speasy.inventories, "tree", tree)
    assert plot_panels._paths({"SET/B"}) == {"SET/B": ["speasy", "cda", "Mission", "SET", "B"]}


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
    assert set(plot_panels._paths(wanted)) == wanted
