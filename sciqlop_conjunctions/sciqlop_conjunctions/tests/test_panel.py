"""The dock, driven as a user would, on made-up orbits."""
import threading
from datetime import datetime, timezone

import pytest

pytest.importorskip("SciQLop")

from pydantic import BaseModel, Field
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit

from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.conditions import BUILTIN, RADIAL_ALIGNMENT
from sciqlop_conjunctions.model import Condition, ConjunctionError, InvalidSearch, Limit
from sciqlop_conjunctions.orbits import CircularOrbit

from .test_api import Conditions

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
ORBITS = {"JUICE": CircularOrbit(1, 0, T0), "Solar Orbiter": CircularOrbit(0.5, 1, T0), "Parker Solar Probe": CircularOrbit(0.72, 5.4, T0)}
PERIOD = tuple(datetime(y, 1, 1, tzinfo=timezone.utc) for y in (2020, 2030))


@pytest.fixture(scope="session")
def qapp_cls():
    from SciQLop.core.sciqlop_application import SciQLopApp
    return SciQLopApp


class MockApi(ConjunctionsApi):
    """The real API on made-up orbits, that can be held back or made to fail."""

    def __init__(self, *conditions):
        super().__init__(Conditions(*BUILTIN, *conditions))
        self.go, self.fail, self.searches, self.threads, self.cancel = threading.Event(), None, [], [], None
        self.go.set()
        self.known = {body: PERIOD for body in ORBITS}

    def bodies(self):
        if isinstance(self.known, Exception):
            raise self.known
        return self.known

    def find(self, search, orbits=None, progress=None, cancel=None):
        self.searches.append(search)
        self.threads.append(threading.current_thread())
        self.cancel = cancel
        progress(0.25)
        assert self.go.wait(5)
        if self.fail:
            raise self.fail
        return super().find(search, orbits=ORBITS, progress=progress)


@pytest.fixture
def api():
    return MockApi()


@pytest.fixture
def panel(qtbot, api):
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    p = ConjunctionsPanel(api)
    qtbot.addWidget(p)
    p.resize(1200, 800)
    p.show()
    return p


def fill(panel, partners=("Solar Orbiter",), start="2024-01-01", stop="2024-12-01"):
    form = panel.form
    form.reference.setEditText("JUICE")
    for partner in partners:
        form.partners.add(partner)
    form.set_period(datetime.fromisoformat(start), datetime.fromisoformat(stop))


def search(qtbot, panel):
    qtbot.mouseClick(panel.find_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not panel.searching, timeout=5000)


def test_the_form_gives_the_search_it_shows(panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    panel.form.match.setCurrentIndex(1)
    panel.form.merge_gap.setValue(2)
    s = panel.form.search()
    assert (s.reference, s.partners, s.match, s.merge_gap) == ("JUICE", ("Solar Orbiter", "Parker Solar Probe"), "all", 7200)
    assert (s.start.isoformat(), s.stop.isoformat()) == ("2024-01-01T00:00:00+00:00", "2024-12-01T00:00:00+00:00")
    use, = s.conditions
    assert use.id == RADIAL_ALIGNMENT.id and use.limit == Limit(max=5)


def test_a_condition_gets_its_fields_from_its_parameters(panel):
    box = panel.form.add_condition("sciqlop_conjunctions.same_plasma")
    box.field("wind_speed").setText("300")
    box.field("wind_speed_max").setText("600")
    box.minimum.setText("")
    box.maximum.setText("3.5")
    assert box.use().params == {"wind_speed": 300, "wind_speed_max": 600} and box.use().limit == Limit(max=3.5)
    box.field("wind_speed_max").setText("")
    assert box.use().params == {"wind_speed": 300}


def test_every_kind_of_parameter_has_a_field(qtbot):
    from typing import Literal
    from sciqlop_conjunctions.form import ConditionBox

    class Params(BaseModel):
        side: Literal["day", "night"] = "night"
        strict: bool = True
        count: int = Field(3, title="How many")
    box = ConditionBox(Condition("x.y", "Mine", "", "Angle", "deg", Limit(max=1), RADIAL_ALIGNMENT.evaluate, Params))
    qtbot.addWidget(box)
    assert box.use().params == {"side": "night", "strict": True, "count": 3}
    box.field("side").setCurrentText("day")
    box.field("strict").setChecked(False)
    assert box.use().params == {"side": "day", "strict": False, "count": 3}


def test_a_contributed_condition_is_offered_and_used_ones_are_not(qtbot):
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    mine = Condition("other.mine", "My condition", "", "Angle", "deg", Limit(max=1), RADIAL_ALIGNMENT.evaluate)
    panel = ConjunctionsPanel(MockApi(mine))
    qtbot.addWidget(panel)
    offered = panel.form.offered_conditions()
    assert mine in offered and RADIAL_ALIGNMENT not in offered


@pytest.mark.parametrize("spoil, message", [
    (lambda f: f.reference.setEditText(""), "reference"),
    (lambda f: f.partners.clear(), "partner"),
    (lambda f: f.conditions[0].remove.click(), "condition"),
    (lambda f: f.conditions[0].maximum.setText("abc"), "Radially aligned"),
    (lambda f: f.conditions[0].maximum.setText(""), "Radially aligned"),
    (lambda f: f.set_period(datetime(2024, 2, 1), datetime(2024, 1, 1)), "stop must be after start")])
def test_an_incomplete_form_says_what_is_missing(qtbot, panel, api, spoil, message):
    fill(panel)
    spoil(panel.form)
    assert panel.find_button.isEnabled()
    qtbot.mouseClick(panel.find_button, Qt.LeftButton)
    assert message in panel.message.text().replace("\n", " ") and panel.message.isVisible() and api.searches == []


def test_an_unknown_partner_is_not_added_and_a_name_is_suggested(panel):
    panel.form.partners.add("SolO")
    assert panel.form.partners.names() == [] and "Solar Orbiter" in panel.message.text()
    panel.form.partners.add("solar orbiter")
    assert panel.form.partners.names() == ["Solar Orbiter"] and not panel.message.isVisible()
    panel.form.partners.add("Solar Orbiter")
    assert panel.form.partners.names() == ["Solar Orbiter"]


def test_a_search_shows_its_events_and_the_curve_of_the_first(qtbot, panel, api):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    assert api.threads[0] is not threading.main_thread()
    table = panel.results.table
    assert table.rowCount() == len(panel.results.result.events) > 1
    assert panel.results.title.text().endswith(" events") and len(panel.results.curves.plots) == 1
    x = panel.results.curves.plots[0].x_axis().range()
    first = panel.results.result.events[0]
    assert x.start() < first.start.timestamp() < first.stop.timestamp() < x.stop()


def test_choosing_an_event_after_sorting_shows_that_event(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    table = panel.results.table
    table.sortItems(2, Qt.DescendingOrder)
    durations = [table.item(r, 2).data(Qt.UserRole + 1) for r in range(table.rowCount())]
    assert durations == sorted(durations, reverse=True)
    for row in range(table.rowCount()):
        table.selectRow(row)
        event = panel.results.selected()
        assert event.start.strftime("%Y-%m-%d %H:%M") == table.item(row, 0).text()
        x = panel.results.curves.plots[0].x_axis().range()
        assert x.start() < event.start.timestamp() < event.stop.timestamp() < x.stop()


def test_the_curve_shown_is_scaled_to_the_partner_of_the_event(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    plot = panel.results.curves.plots[0]
    assert len(plot.plottables()) == 2
    for row in range(panel.results.table.rowCount()):
        panel.results.table.selectRow(row)
        event = panel.results.selected()
        times, angles = panel.results.result.curves[event.partners[0]][RADIAL_ALIGNMENT.id]
        x, y = plot.x_axis().range(), plot.y_axis().range()
        seen = angles[(times >= x.start()) & (times <= x.stop())]
        assert y.stop() < 1.2 * max(seen.max(), 5)


def test_finding_nothing_says_how_close_it_got(qtbot, panel):
    fill(panel, stop="2024-03-01")
    search(qtbot, panel)
    assert "No event" in panel.results.title.text() and "Closest to Solar Orbiter: angle" in panel.results.notice.text()
    assert not panel.results.save_bar.isVisible() and panel.results.curves.isVisible()


def test_a_failed_search_says_why_and_keeps_the_form(qtbot, panel, api):
    fill(panel)
    api.fail = ConjunctionError("the server is down")
    search(qtbot, panel)
    assert "the server is down" in panel.message.text()
    assert panel.form.partners.names() == ["Solar Orbiter"] and panel.find_button.isVisible()


def test_an_unexpected_error_is_shown_too(qtbot, panel, api):
    fill(panel)
    api.fail = RuntimeError("bug")
    search(qtbot, panel)
    assert "bug" in panel.message.text()


def test_a_cancelled_search_is_forgotten(qtbot, panel, api):
    fill(panel)
    api.go.clear()
    qtbot.mouseClick(panel.find_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: panel.progress.value() == 25)
    assert panel.cancel_button.isVisible() and not panel.find_button.isVisible()
    qtbot.mouseClick(panel.cancel_button, Qt.LeftButton)
    assert api.cancel() and panel.find_button.isVisible()
    api.go.set()
    api.threads[0].join(5)
    qtbot.wait(50)
    assert panel.results.result is None


def test_3dview_down_is_said_and_can_be_retried(qtbot, api):
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    known, api.known = api.known, ConjunctionError("no 3DView orbits")
    panel = ConjunctionsPanel(api)
    qtbot.addWidget(panel)
    panel.show()
    assert "no 3DView orbits" in panel.message.text() and panel.retry_button.isVisible()
    api.reload_bodies = lambda: setattr(api, "known", known)
    qtbot.mouseClick(panel.retry_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not panel.retry_button.isVisible())
    assert panel.form.reference.count() == 3 and not panel.message.isVisible()


@pytest.fixture
def saved(monkeypatch):
    """Stands in for the catalogs, by path."""
    from sciqlop_conjunctions import catalog
    kept = {}

    def save(result, path=None, replace=False):
        path = path or f"Provider//{result.search.name}"
        if path in kept and not replace:
            raise FileExistsError(path)
        kept[path] = result
        return path
    monkeypatch.setattr(catalog, "save_result", save)
    return kept


def test_saving_uses_the_name_and_never_replaces_silently(qtbot, panel, saved):
    fill(panel)
    search(qtbot, panel)
    bar = panel.results.save_bar
    assert bar.name.text() == "JUICE with Solar Orbiter - radially aligned"
    bar.name.setText("mine")
    qtbot.mouseClick(bar.save, Qt.LeftButton)
    qtbot.waitUntil(lambda: "Provider › mine" in bar.message.text())
    assert saved["Provider//mine"].events[0].attributes["search"] == "mine"

    kept = saved["Provider//mine"]
    qtbot.mouseClick(bar.save, Qt.LeftButton)
    qtbot.waitUntil(bar.replace.isVisible)
    assert saved["Provider//mine"] is kept
    qtbot.mouseClick(bar.replace, Qt.LeftButton)
    qtbot.waitUntil(lambda: saved["Provider//mine"] is not kept)
    qtbot.waitUntil(lambda: not bar.replace.isVisible())


def test_a_name_that_cannot_be_saved_is_explained(qtbot, panel, saved):
    fill(panel)
    search(qtbot, panel)
    panel.results.save_bar.name.setText("a/b")
    qtbot.mouseClick(panel.results.save_bar.save, Qt.LeftButton)
    assert "'/'" in panel.results.save_bar.message.text() and saved == {}


def test_a_second_search_replaces_the_first(qtbot, panel):
    fill(panel)
    search(qtbot, panel)
    panel.form.add_condition("sciqlop_conjunctions.distance").maximum.setText("3")
    search(qtbot, panel)
    assert len(panel.results.curves.plots) == 2 and panel.results.table.columnCount() == 7


def test_plots_stay_readable_in_a_small_window(qtbot, panel):
    panel.resize(700, 400)
    fill(panel)
    for name in ("distance", "same_plasma", "longitude_difference"):
        panel.form.add_condition(f"sciqlop_conjunctions.{name}").minimum.setText("0")
    search(qtbot, panel)
    qtbot.waitUntil(lambda: all(plot.height() >= 150 for plot in panel.results.curves.plots))
    assert len(panel.results.curves.plots) == 4


def test_every_field_has_an_accessible_name(panel):
    unnamed = [w for w in panel.findChildren(QLineEdit)
               if w.objectName() != "qt_spinbox_lineedit" and not w.accessibleName() and w.isVisible()
               and not (w.parent().accessibleName())]
    assert unnamed == []


def test_closing_during_a_search_is_safe(qtbot, api):
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    import shiboken6
    panel = ConjunctionsPanel(api)
    panel.show()
    fill(panel)
    api.go.clear()
    qtbot.mouseClick(panel.find_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: len(api.threads) == 1)
    shiboken6.delete(panel)
    assert api.cancel()
    api.go.set()
    api.threads[0].join(5)
    qtbot.wait(20)
