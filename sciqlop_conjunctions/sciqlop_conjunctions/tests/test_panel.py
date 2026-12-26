"""The dock, driven as a user would, on made-up orbits."""
import threading
from datetime import datetime, timezone

import pytest

pytest.importorskip("SciQLop")

from pydantic import BaseModel, Field
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFormLayout, QGroupBox, QLineEdit, QProxyStyle, QStyle

from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.conditions import RADIAL_ALIGNMENT
from sciqlop_conjunctions.model import Condition, ConjunctionError, InvalidSearch, Limit
from sciqlop_conjunctions.orbits import CircularOrbit

from .test_api import Conditions

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
ORBITS = {"JUICE": CircularOrbit(1, 0, T0), "Solar Orbiter": CircularOrbit(0.5, 1, T0), "Parker Solar Probe": CircularOrbit(0.72, 5.4, T0)}
PERIOD = tuple(datetime(y, 1, 1, tzinfo=timezone.utc) for y in (2020, 2030))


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
    assert use.id == RADIAL_ALIGNMENT.id and use.limit == Limit(max=10)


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
    assert " events - " in panel.results.title.text() and len(panel.results.curves.plots) == 1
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


def test_any_failure_to_list_the_spacecraft_is_said_and_can_be_retried(qtbot, api):
    """It was only written in the log: the form looked ready, and refused every name."""
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    api.known = OSError(22, "Invalid argument")
    panel = ConjunctionsPanel(api)
    qtbot.addWidget(panel)
    panel.show()
    assert "Invalid argument" in panel.message.text() and panel.retry_button.isVisible()


def test_a_name_is_not_called_unknown_when_no_list_came(qtbot, api):
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    api.known = ConjunctionError("no 3DView orbits")
    panel = ConjunctionsPanel(api)
    qtbot.addWidget(panel)
    panel.show()
    panel.form.partners.add("solar orbiter")
    assert "has no spacecraft" not in panel.message.text() and "not loaded" in panel.message.text()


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
    assert len(panel.results.curves.plots) == 2 and panel.results.table.columnCount() == 8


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


def pick_typed(qtbot, box, typed):
    """Type, go down to the first name offered, press Enter: with the keys going where Qt sends them."""
    box.setFocus()
    qtbot.keyClicks(box.lineEdit(), typed)
    popup = box.completer().popup()
    qtbot.waitUntil(popup.isVisible)
    qtbot.keyClick(popup, Qt.Key_Down)
    qtbot.keyClick(popup, Qt.Key_Return)
    qtbot.wait(20)


@pytest.mark.parametrize("typed, name", [("park", "Parker Solar Probe"), ("orb", "Solar Orbiter"), ("solar", None), ("jui", "JUICE")])
def test_picking_a_completion_with_the_keyboard_adds_only_that_one(qtbot, panel, typed, name):
    box = panel.form.partners.entry
    pick_typed(qtbot, box, typed)
    names = panel.form.partners.names()
    assert len(names) == 1 and typed in names[0].lower() and (name is None or names == [name])
    assert box.currentText() == ""


def test_typing_a_full_name_and_enter_adds_it(qtbot, panel):
    box = panel.form.partners.entry
    qtbot.keyClicks(box.lineEdit(), "Solar Orbiter")
    box.completer().popup().hide()
    qtbot.keyClick(box.lineEdit(), Qt.Key_Return)
    qtbot.waitUntil(lambda: panel.form.partners.names() == ["Solar Orbiter"])
    qtbot.keyClicks(box.lineEdit(), "SolX")
    box.completer().popup().hide()
    qtbot.keyClick(box.lineEdit(), Qt.Key_Return)
    qtbot.waitUntil(panel.message.isVisible)
    assert box.currentText() == "SolX"


def test_the_down_key_offers_the_list_and_adds_nothing(qtbot, panel):
    box = panel.form.partners.entry
    qtbot.keyClick(box, Qt.Key_Down)
    qtbot.wait(20)
    assert box.view().isVisible() and panel.form.partners.names() == []
    box.hidePopup()


def test_the_wheel_never_changes_the_search(qtbot, panel):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox
    fill(panel)
    panel.form.reference.setCurrentIndex(0)
    before = panel.form.search()
    for kind in (QComboBox, QAbstractSpinBox):
        for widget in panel.form.findChildren(kind):
            for focused in (False, True):
                widget.setFocus() if focused else widget.clearFocus()
                QApplication.sendEvent(widget, QWheelEvent(QPointF(5, 5), widget.mapToGlobal(QPointF(5, 5)), QPoint(), QPoint(0, -120),
                                                           Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    qtbot.wait(20)
    assert panel.form.search() == before


def test_a_partner_typed_but_not_entered_is_used_or_refused(panel):
    fill(panel)
    panel.form.partners.entry.setEditText("parker solar probe")
    assert panel.form.search().partners == ("Solar Orbiter", "Parker Solar Probe")
    panel.form.partners.entry.setEditText("SolX")
    with pytest.raises(InvalidSearch, match="SolX"):
        panel.form.search()


def test_the_reference_can_be_typed_in_any_case(panel):
    fill(panel)
    panel.form.reference.setEditText(" juice")
    assert panel.form.search().reference == "JUICE"


def test_a_blank_field_is_refused_unless_optional(panel):
    box = panel.form.add_condition("sciqlop_conjunctions.same_plasma")
    box.field("wind_speed").setText("")
    with pytest.raises(InvalidSearch, match="Solar wind speed"):
        box.use()


def condition_box(qtbot, params, **kwargs):
    from sciqlop_conjunctions.form import ConditionBox
    box = ConditionBox(Condition("x.y", "Mine", "", "Angle", "deg", Limit(max=kwargs.get("max", 1)), RADIAL_ALIGNMENT.evaluate, params))
    qtbot.addWidget(box)
    return box


def test_defaults_are_used_exactly(qtbot):
    class Params(BaseModel):
        distance: float = 1234567.0
    box = condition_box(qtbot, Params, max=1234567.25)
    assert box.use().params == {"distance": 1234567.0} and box.use().limit.max == 1234567.25
    assert box.field("distance").text() == "1234567"


def test_fields_without_a_default_are_blank_and_must_be_filled(qtbot):
    class Params(BaseModel):
        station: str
        count: int
        strict: bool
    box = condition_box(qtbot, Params)
    assert box.field("station").text() == box.field("count").text() == "" and not box.field("strict").isChecked()
    with pytest.raises(InvalidSearch, match="Station"):
        box.use()
    box.field("station").setText("Nançay")
    box.field("count").setText("2")
    assert box.use().params == {"station": "Nançay", "count": 2, "strict": False}


def test_unusual_parameters_do_not_break_the_form(qtbot):
    from enum import Enum

    class Side(Enum):
        DAY = "day"
        NIGHT = "night"

    class Inner(BaseModel):
        a: int = 1

    class Params(BaseModel):
        side: Side = Side.NIGHT
        speeds: list[float] = Field(default_factory=lambda: [1.0, 2.0])
        inner: Inner = Inner()
        made: float = Field(default_factory=lambda: 3.0, json_schema_extra=lambda schema: None)
    box = condition_box(qtbot, Params)
    validated = Params.model_validate(box.use().params)
    assert validated == Params() and box.field("made").text() == "3"
    box.field("side").setCurrentIndex(0)
    assert Params.model_validate(box.use().params).side is Side.DAY
    assert not box.field("speeds").isEnabled()


def test_a_parameter_that_cannot_be_filled_in_here_is_explained(qtbot):
    class Params(BaseModel):
        speeds: list[float]
    with pytest.raises(InvalidSearch, match="Speeds"):
        condition_box(qtbot, Params).use()


def test_events_that_cannot_be_shown_are_explained(qtbot, panel, monkeypatch):
    fill(panel)
    monkeypatch.setattr(panel.results, "show_result", lambda *_: 1 / 0)
    search(qtbot, panel)
    assert "division by zero" in panel.message.text() and panel.message.isVisible()


def test_replacing_only_touches_the_catalog_asked_about(qtbot, panel, monkeypatch):
    from sciqlop_conjunctions import catalog
    go, saves = threading.Event(), []

    def save(result, path=None, replace=False):
        saves.append((result.search.name, replace))
        go.wait(5)
        if not replace:
            raise FileExistsError
        return result.search.name
    monkeypatch.setattr(catalog, "save_result", save)
    fill(panel)
    search(qtbot, panel)
    bar = panel.results.save_bar
    bar.name.setText("mine")
    qtbot.keyClick(bar.name, Qt.Key_Return)
    qtbot.keyClick(bar.name, Qt.Key_Return)
    bar.name.selectAll()
    qtbot.keyClicks(bar.name, "precious")
    go.set()
    qtbot.waitUntil(bar.replace.isVisible)
    assert "mine" in bar.message.text()
    qtbot.mouseClick(bar.replace, Qt.LeftButton)
    qtbot.waitUntil(lambda: "Saved" in bar.message.text())
    assert saves == [("mine", False), ("mine", True)]


def test_each_curve_says_which_condition_it_is(qtbot, panel):
    from PySide6.QtWidgets import QLabel
    fill(panel)
    panel.form.add_condition("sciqlop_conjunctions.parker_connection")
    search(qtbot, panel)
    shown = {label.text() for label in panel.results.curves.findChildren(QLabel)}
    assert {"Radially aligned: angle at most 10 deg (red line)", "Magnetically connected: angle at most 5 deg (red line)"} <= shown


def test_no_curve_looks_like_the_limit():
    from sciqlop_conjunctions.results import _CURVES, _LIMIT
    hues = [abs((color.hue() - _LIMIT.hue() + 180) % 360 - 180) for color in _CURVES]
    assert min(hues) >= 30


def test_the_names_of_the_curves_are_side_by_side_to_hide_less(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    assert panel.results.curves.plots[0].legend().columns() == 2


def test_the_keyboard_stays_on_the_button_after_a_search(qtbot, panel, api):
    panel.activateWindow()
    fill(panel)
    panel.find_button.setFocus()
    api.go.clear()
    qtbot.keyClick(panel.find_button, Qt.Key_Space)
    assert panel.focusWidget() is panel.cancel_button
    api.go.set()
    qtbot.waitUntil(lambda: not panel.searching)
    assert panel.focusWidget() is panel.find_button


def test_measured_wind_is_looked_up_when_asked(qtbot, panel, api):
    from dataclasses import replace
    asked = []

    def measure(result, cancel=None):
        asked.append(threading.current_thread())
        return replace(result, events=tuple(replace(e, attributes=e.attributes | {
            "reference_measured_fraction": 0.0, "partner_measured_wind_speed": 350.0, "partner_measured_fraction": 1.0})
            for e in result.events))
    api.with_measured_wind = measure
    fill(panel)
    search(qtbot, panel)
    assert asked == [] and panel.results.table.columnCount() == 7
    panel.form.measured_wind.setChecked(True)
    search(qtbot, panel)
    assert len(asked) == 1 and asked[0] is not threading.main_thread()
    assert panel.results.table.columnCount() == 8


def restarted(qtbot, api, history):
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    panel = ConjunctionsPanel(api, history)
    qtbot.addWidget(panel)
    panel.resize(1200, 800)
    panel.show()
    return panel


def test_the_last_search_comes_back_after_a_restart(qtbot, api, tmp_path):
    from sciqlop_conjunctions.history import History
    panel = restarted(qtbot, api, History(tmp_path / "s.json"))
    assert not panel.recent.isEnabled()
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    form = panel.form
    form.match.setCurrentIndex(1)
    form.merge_gap.setValue(3)
    form.min_duration.setValue(1)
    form.measured_wind.setChecked(True)
    api.with_measured_wind = lambda result, cancel=None: result
    form.conditions[0].remove.click()
    box = form.add_condition("sciqlop_conjunctions.parker_connection")
    box.minimum.setText("1.5")
    box.maximum.setText("12.25")
    box.field("wind_speed").setText("310")
    box.field("wind_speed_max").setText("620")
    search(qtbot, panel)
    asked = form.search()
    again = restarted(qtbot, api, History(tmp_path / "s.json"))
    assert again.form.search() == asked and again.form.measured_wind.isChecked()
    assert again.recent.isEnabled()


def test_a_recent_search_fills_the_form_again(qtbot, panel):
    fill(panel)
    search(qtbot, panel)
    first = panel.form.search()
    panel.form.partners.clear()
    panel.form.partners.add("Parker Solar Probe")
    panel.form.add_condition("sciqlop_conjunctions.distance").maximum.setText("2")
    search(qtbot, panel)
    panel.recent.menu().aboutToShow.emit()
    newest, oldest = panel.recent.menu().actions()
    assert "Solar Orbiter" in oldest.text() and "2024" in oldest.text()
    oldest.trigger()
    assert panel.form.search() == first and len(panel.form.conditions) == 1


def test_what_a_recent_search_lost_is_said(qtbot, api, tmp_path):
    from sciqlop_conjunctions.history import History
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    panel = restarted(qtbot, api, History(tmp_path / "s.json"))
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    del api.known["Parker Solar Probe"]
    again = restarted(qtbot, api, History(tmp_path / "s.json"))
    assert again.form.partners.names() == ["Solar Orbiter"]
    assert "Parker Solar Probe" in again.message.text() and again.message.isVisible()


@pytest.mark.parametrize("match, years", [("all", (2022, 2026)), ("any", (2021, 2028))])
def test_all_the_dates_with_known_orbits(panel, match, years):
    day = lambda y: datetime(y, 1, 1, tzinfo=timezone.utc)
    panel.form.set_bodies({"JUICE": (day(2021), day(2030)), "Solar Orbiter": (day(2020), day(2026)),
                           "Parker Solar Probe": (day(2022), day(2028))})
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    panel.form.match.setCurrentIndex(("any", "all").index(match))
    panel.form.all_dates.click()
    s = panel.form.search()
    assert (s.start.year, s.stop.year) == years


def test_no_common_date_is_said(panel):
    day = lambda y: datetime(y, 1, 1, tzinfo=timezone.utc)
    panel.form.set_bodies({"JUICE": (day(2021), day(2030)), "Solar Orbiter": (day(1980), day(1990))})
    fill(panel)
    panel.form.all_dates.click()
    assert "no date" in panel.message.text()


def test_the_solar_wind_spacecraft_are_added_at_once(panel):
    day = lambda y: datetime(y, 1, 1, tzinfo=timezone.utc)
    known = {name: (day(2020), day(2030)) for name in ("JUICE", "Earth", "Solar Orbiter", "Voyager_1", "Venus")}
    panel.form.set_bodies(known | {"Helios1": (day(1974), day(1981))})
    fill(panel, ())
    panel.form.usual_partners.click()
    assert panel.form.partners.names() == ["Earth", "Solar Orbiter"]


@pytest.mark.parametrize("year, offered", [(2008, ["ULYSSES"]), (2021, [])])
def test_a_spacecraft_is_not_offered_after_its_mission(panel, year, offered):
    """3DView knows the orbit of Ulysses until 2050, but it was switched off in 2009."""
    day = lambda y: datetime(y, 1, 1, tzinfo=timezone.utc)
    panel.form.set_bodies({"Venus": (day(1900), day(2050)), "ULYSSES": (day(1990), day(2050))})
    panel.form.set_period(datetime(year, 1, 1), datetime(year, 7, 1))
    panel.form.reference.setEditText("Venus")
    panel.form.usual_partners.click()
    assert panel.form.partners.names() == offered


def test_the_whole_period_can_be_seen_again(qtbot, panel):
    fill(panel)
    search(qtbot, panel)
    result = panel.results
    first = result.curves.plots[0].x_axis().range().stop() - result.curves.plots[0].x_axis().range().start()
    result.whole.click()
    x = result.curves.plots[0].x_axis().range()
    assert x.stop() - x.start() > first and x.stop() - x.start() > 300 * 86400
    result.table.selectRow(0)
    result.table.clicked.emit(result.table.model().index(0, 0))
    x = result.curves.plots[0].x_axis().range()
    assert x.stop() - x.start() == pytest.approx(first, rel=0.01)


def test_the_table_can_be_copied(qtbot, panel):
    from PySide6.QtWidgets import QApplication
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    panel.results.save_bar.copy.click()
    lines = QApplication.clipboard().text().splitlines()
    assert len(lines) == 1 + len(panel.results.result.events) and lines[0].startswith("Start (UTC)\tStop (UTC)")


@pytest.fixture
def plots(monkeypatch):
    from sciqlop_conjunctions import plot_panels
    shown = []
    monkeypatch.setattr(plot_panels, "names", lambda: ["Panel A", "Panel B"])
    monkeypatch.setattr(plot_panels, "show", lambda name, start, stop: shown.append((name, start, stop)))
    return shown


def test_an_event_is_shown_in_a_plot_panel_as_each_spacecraft_sees_it(qtbot, panel, plots):
    fill(panel)
    panel.form.conditions[0].remove.click()
    panel.form.add_condition("sciqlop_conjunctions.same_plasma")
    search(qtbot, panel)
    menu = panel.results.show_in_plot.menu()
    menu.aboutToShow.emit()
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert len(texts) == 6 and sum("JUICE" in t for t in texts) == sum("Solar Orbiter" in t for t in texts) == 3
    next(a for a in menu.actions() if "Panel B" in a.text() and "Solar Orbiter" in a.text()).trigger()
    name, start, stop = plots[0]
    seen = panel.results.selected().attributes["partner_start"]
    assert name == "Panel B" and start.isoformat()[:19] == seen[:19]


def test_every_event_is_marked_and_the_selected_one_stands_out(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    shown, = panel.results.curves.marked
    assert len(shown) == len(panel.results.result.events) > 1
    for row in range(panel.results.table.rowCount()):
        panel.results.table.selectRow(row)
        index = panel.results.table.event_index()
        strong = [i for i, span in enumerate(shown) if span.color().alpha() > 40]
        assert strong == [index]


def test_wide_titles_are_on_several_lines(qtbot, panel):
    fill(panel)
    panel.form.add_condition("sciqlop_conjunctions.same_plasma").field("wind_speed_max").setText("600")
    search(qtbot, panel)
    table = panel.results.table
    titles = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert max(len(line) for t in titles for line in t.split("\n")) <= 24


def test_a_title_uses_the_width_of_its_column(qtbot):
    from sciqlop_conjunctions.presentation import Cell, Column
    from sciqlop_conjunctions.results import EventTable
    table = EventTable()
    qtbot.addWidget(table)
    table.show_events([Column("Measured wind, reference and partner (km/s)")] * 2, [[Cell("401 / 350 (47% of the time)", 1), Cell("401", 1)]])
    assert [table.horizontalHeaderItem(c).text().count("\n") for c in (0, 1)] == [1, 4]


def test_columns_are_no_wider_than_what_they_show(qtbot, found):
    table = found.table
    for c in range(table.columnCount() - 1):
        title = max(table.fontMetrics().horizontalAdvance(line) for line in table.horizontalHeaderItem(c).text().split("\n"))
        assert title < table.columnWidth(c) <= max(title + 45, table.sizeHintForColumn(c))


def test_the_progress_does_not_look_finished_while_the_wind_is_looked_up(qtbot, panel, api):
    looking = threading.Event()

    def measure(result, cancel=None):
        looking.set()
        assert api.go.wait(5)
        return result
    api.with_measured_wind = measure
    fill(panel)
    panel.form.measured_wind.setChecked(True)
    find, go = api.find, api.go
    api.find = lambda *a, **k: (find(*a, **k), go.clear())[0]
    qtbot.mouseClick(panel.find_button, Qt.LeftButton)
    qtbot.waitUntil(looking.is_set)
    qtbot.waitUntil(lambda: "wind" in panel.message.text() and panel.progress.maximum() == 0)
    go.set()
    qtbot.waitUntil(lambda: not panel.searching)
    assert not panel.message.isVisible() and panel.progress.maximum() == 100


def test_the_coverage_is_shown_for_a_name_typed_in_any_case(panel):
    panel.form.reference.setEditText("juice ")
    assert "2020-01-01 to 2030-01-01" in panel.form._coverage.text()


def test_messages_use_the_words_of_the_form(panel):
    box = panel.form.add_condition("sciqlop_conjunctions.same_plasma")
    box.field("wind_speed_max").setText("300")
    with pytest.raises(InvalidSearch) as e:
        box.use()
    assert "wind_speed" not in str(e.value) and "300" in str(e.value)
    box.field("wind_speed_max").setText("")
    box.maximum.setText("abc")
    with pytest.raises(InvalidSearch, match="At most"):
        box.use()


def test_the_results_say_which_search_they_are_from(qtbot, panel, api):
    fill(panel)
    search(qtbot, panel)
    panel.form.partners.clear()
    panel.form.partners.add("Parker Solar Probe")
    api.fail = ConjunctionError("the server is down")
    search(qtbot, panel)
    assert "Solar Orbiter" in panel.results.title.text() and "2024-01-01" in panel.results.title.text()


def test_the_map_shows_where_the_spacecraft_of_the_event_are(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"))
    search(qtbot, panel)
    result = panel.results
    for row in range(result.table.rowCount()):
        result.table.selectRow(row)
        assert result.map.bodies() == ["JUICE", *result.selected().partners]


def test_the_map_can_be_hidden_and_stays_so(qtbot, panel):
    fill(panel)
    search(qtbot, panel)
    panel.results.show_map.trigger()
    assert not panel.results.map.isVisible()
    search(qtbot, panel)
    assert not panel.results.map.isVisible() and panel.results.curves.isVisible()


def test_the_notes_of_the_selected_event_are_always_in_sight(qtbot, panel, monkeypatch):
    from dataclasses import replace
    from sciqlop_conjunctions.api import ConjunctionsApi

    def measured(self, result, orbits=None, cancel=None):
        return replace(result, events=tuple(replace(e, attributes=e.attributes | {
            "parker_connection_with_measured_wind": 17.7, "parker_connection_measured_wind_agrees": i == 1}) for i, e in enumerate(result.events)))
    monkeypatch.setattr(ConjunctionsApi, "with_measured_wind", measured)
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"), stop="2026-01-01")
    panel.form.measured_wind.setChecked(True)
    search(qtbot, panel)
    result = panel.results
    assert result.table.rowCount() > 1
    assert "measured wind" in result.about.text() and result.about.isVisible()
    result.table.selectRow(1)
    assert "measured wind" not in result.about.text()


@pytest.fixture
def found(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"), stop="2026-01-01")
    search(qtbot, panel)
    assert panel.results.table.rowCount() > 2
    return panel.results


@pytest.fixture
def in_catalog(monkeypatch):
    from sciqlop_conjunctions import catalog
    results = []
    monkeypatch.setattr(catalog, "save_result", lambda result, path=None, replace=False: results.append(result) or "Catalogs//x")
    return results


def starts(events):
    return [e.start for e in events]


def save(qtbot, results, in_catalog):
    before = len(in_catalog)
    qtbot.mouseClick(results.save_bar.save, Qt.LeftButton)
    qtbot.waitUntil(lambda: len(in_catalog) > before, timeout=5000)
    return in_catalog[-1]


def test_every_event_is_saved_unless_it_is_unticked(qtbot, found, in_catalog):
    assert found.save_bar.save.text() == "Save as catalog"
    assert starts(save(qtbot, found, in_catalog).events) == starts(found.result.events)


def test_an_unticked_event_is_not_saved_nor_copied_in_any_order_shown(qtbot, found, in_catalog):
    count = found.table.rowCount()
    found.save_bar.name.setText("my choice")
    found.table.sortItems(2, Qt.DescendingOrder)
    left_out = found.result.events[found.table.item(0, 0).data(Qt.UserRole)]
    found.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert found.save_bar.save.text() == f"Save {count - 1} of {count} events"
    result = save(qtbot, found, in_catalog)
    assert starts(result.events) == [t for t in starts(found.result.events) if t != left_out.start] and result.search.name == "my choice"
    found.save_bar.copy.click()
    assert len(QGuiApplication.clipboard().text().splitlines()) == count  # the titles and all but one


def tick(results, start):
    """Chooses what starts so in the menu."""
    results.tick.menu().aboutToShow.emit()
    next(a for a in results.tick.menu().actions() if a.text().startswith(start)).trigger()


def test_all_events_can_be_ticked_or_unticked_at_once(qtbot, found, in_catalog):
    tick(found, "None")
    assert not any(found.table.item(r, 0).checkState() == Qt.Checked for r in range(found.table.rowCount()))
    qtbot.mouseClick(found.save_bar.save, Qt.LeftButton)
    assert "Tick at least one event" in found.save_bar.message.text() and in_catalog == []
    found.table.item(0, 0).setCheckState(Qt.Checked)
    assert found.save_bar.message.text() == ""
    tick(found, f"All ({found.table.rowCount()})")
    assert found.save_bar.save.text() == "Save as catalog"


def test_a_new_search_starts_with_every_event_ticked(qtbot, panel, found):
    found.table.item(0, 0).setCheckState(Qt.Unchecked)
    search(qtbot, panel)
    assert len(found.table.ticked()) == found.table.rowCount() and found.save_bar.save.text() == "Save as catalog"


def test_the_data_of_the_selected_event_is_plotted(qtbot, found, monkeypatch):
    from sciqlop_conjunctions import plot_panels
    asked = []
    monkeypatch.setattr(plot_panels, "show_data", lambda *a: asked.append(a) or ["solar wind data for JUICE", "speed for ACE"])
    found.table.selectRow(1)
    qtbot.mouseClick(found.plot_data, Qt.LeftButton)
    event = found.selected()
    (name, seen, start, stop), = asked
    assert name == f"JUICE - {event.partners[0]} {event.start:%Y-%m-%d}" and (start, stop) == (event.start, event.stop)
    assert [p.body for p in seen] == ["JUICE", event.partners[0]]
    assert "Not known at that time: solar wind data for JUICE; speed for ACE." in found.about.text()


def test_an_event_to_come_has_no_data_yet(qtbot, found, monkeypatch):
    from dataclasses import replace
    from datetime import timedelta
    from sciqlop_conjunctions import plot_panels
    monkeypatch.setattr(plot_panels, "show_data", lambda *a: pytest.fail("nothing to plot"))
    later = datetime.now(timezone.utc) + timedelta(days=30)
    event = replace(found.selected(), start=later, stop=later + timedelta(days=1))
    monkeypatch.setattr(found, "selected", lambda: event)
    qtbot.mouseClick(found.plot_data, Qt.LeftButton)
    assert "This event is still to come: there is no data yet" in found.about.text()


def test_a_plot_that_cannot_be_made_is_explained(qtbot, found, monkeypatch):
    from sciqlop_conjunctions import plot_panels

    def fail(*_):
        raise ValueError("not found in the products tree")
    monkeypatch.setattr(plot_panels, "show_data", fail)
    qtbot.mouseClick(found.plot_data, Qt.LeftButton)
    assert "Could not plot the data: not found in the products tree" in found.about.text()


def test_a_first_visit_offers_examples_that_fill_the_form_and_search(qtbot, api, monkeypatch):
    from sciqlop_conjunctions import panel as module
    from sciqlop_conjunctions.examples import Example
    from sciqlop_conjunctions.model import Search
    search = Search(name="x", reference="JUICE", partners=("Solar Orbiter",), start="2024-01-01", stop="2024-12-01",
                    conditions=[{"id": RADIAL_ALIGNMENT.id}])
    monkeypatch.setattr(module, "examples", lambda now: [Example("Who is aligned with JUICE?", search)])
    panel = module.ConjunctionsPanel(api)
    qtbot.addWidget(panel)
    panel.resize(1200, 800)
    panel.show()
    button, = panel.results.examples
    assert button.text() == "Who is aligned with JUICE?" and button.isVisible() and button.y() < 200
    qtbot.mouseClick(button, Qt.LeftButton)
    qtbot.waitUntil(lambda: panel.results.result is not None and not panel.searching, timeout=5000)
    assert panel.form.search().partners == ("Solar Orbiter",) and panel.results.result.events
    assert not button.isVisible()


def test_examples_wait_for_the_orbits(qtbot, api, monkeypatch):
    from sciqlop_conjunctions.panel import ConjunctionsPanel

    def down():
        raise ConjunctionError("3DView is down")
    monkeypatch.setattr(api, "bodies", down)
    p = ConjunctionsPanel(api)
    qtbot.addWidget(p)
    p.show()
    assert p.results.examples == []


def test_long_catalog_names_do_not_widen_the_form(panel):
    """SciQLop gives every drop-down the width of its longest entry: the form took 1161 px once a catalog was offered."""
    form = panel.form
    before = form.minimumSizeHint().width(), form.width()
    form.during.choose(f"Remote//amda//{'a long name ' * 20}")
    QApplication.processEvents()
    assert (form.minimumSizeHint().width(), form.width()) == before


class _MacRules(QProxyStyle):
    """Where forms differ on macOS: fields keep their own width, and the form is centered."""

    def styleHint(self, hint, *args):
        return {QStyle.SH_FormLayoutFieldGrowthPolicy: QFormLayout.FieldsStayAtSizeHint.value,
                QStyle.SH_FormLayoutFormAlignment: int(Qt.AlignHCenter | Qt.AlignTop)}.get(hint, super().styleHint(hint, *args))


def _places(form, style):
    box = form.findChildren(QGroupBox)[0]
    for w in (form, box):
        w.setStyle(style)
    form.resize(form.width() + 1, form.height())
    form.resize(form.width() - 1, form.height())
    QApplication.processEvents()
    return [(w.x(), w.width()) for w in (form.reference, form.during, form.match, form.start, box.maximum)]


def test_the_form_looks_the_same_on_macos(panel):
    fill(panel)
    here, there = QProxyStyle(), _MacRules()
    assert _places(panel.form, there) == _places(panel.form, here)


def test_a_search_can_be_limited_to_the_events_of_a_catalog(qtbot, panel, monkeypatch):
    from sciqlop_conjunctions import catalog
    monkeypatch.setattr(catalog, "paths", lambda: ["Provider//Mine//CMEs", "Provider//Mine//Another"])
    monkeypatch.setattr(catalog, "intervals", lambda path: [(0.0, 1.0)])
    fill(panel)
    during = panel.form.during
    assert panel.form.search().during is None
    qtbot.mouseClick(during.button, Qt.LeftButton)
    qtbot.keyClicks(during.chooser.search, "cme")
    qtbot.keyClick(during.chooser.search, Qt.Key_Return)
    assert panel.form.search().during == "Provider//Mine//CMEs"
    search(qtbot, panel)
    assert panel.results.result.events == ()


def test_a_recent_search_brings_back_its_catalog(panel):
    from sciqlop_conjunctions.model import Search
    fill(panel)
    asked = Search.model_validate({**panel.form.search().model_dump(), "during": "Provider//Mine//CMEs"})
    panel.form.show_search(asked)
    assert panel.form.search().during == "Provider//Mine//CMEs"
    panel.form.show_search(asked.model_copy(update={"during": None}))
    assert panel.form.search().during is None


def test_several_events_are_shown_at_a_glance_and_chosen_there(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"), stop="2026-01-01")
    search(qtbot, panel)
    results = panel.results
    assert len(results.result.events) > 1 and results.timeline.isVisible()
    index, _, bar = results.timeline.bars()[-1]
    qtbot.mouseClick(results.timeline, Qt.LeftButton, pos=bar.center().toPoint())
    assert results.selected() is results.result.events[index] and results.timeline.selected == index
    results.table.selectRow(0)
    assert results.timeline.selected == results.table.event_index()


def test_a_single_event_needs_no_timeline(qtbot, panel):
    fill(panel, start="2024-05-01", stop="2024-08-01")
    search(qtbot, panel)
    assert len(panel.results.result.events) == 1 and not panel.results.timeline.isVisible()


def test_the_list_of_partners_takes_no_room_when_empty(qtbot, panel):
    partners = panel.form.partners
    assert not partners._list.isVisible()
    partners.add("Solar Orbiter")
    assert partners._list.isVisible()
    one = partners._list.height()
    partners.add("Parker Solar Probe")
    qtbot.waitUntil(lambda: partners._list.height() > one)
    partners.clear()
    assert not partners._list.isVisible()


def test_any_or_all_is_only_asked_with_several_partners(panel):
    form = panel.form
    form.partners.add("Solar Orbiter")
    assert not form.match.isVisible()
    form.partners.add("Parker Solar Probe")
    assert form.match.isVisible()
    form.match.setCurrentIndex(1)
    form.partners.clear()
    assert not form.match.isVisible()


def test_a_warning_is_more_than_a_color(qtbot):
    """The theme gives every cell of the selected row the same color."""
    from sciqlop_conjunctions.presentation import Cell, Column
    from sciqlop_conjunctions.results import EventTable
    table = EventTable()
    qtbot.addWidget(table)
    table.show_events([Column("a"), Column("b")], [[Cell("1", 1), Cell("17.7", 17.7, "Outside the limit")]])
    assert (table.item(0, 0).text(), table.item(0, 1).text()) == ("1", "⚠ 17.7")


@pytest.fixture
def opened(monkeypatch, api):
    """What the API gives for a saved catalog: the first search of the mock, renamed."""
    from sciqlop_conjunctions import catalog
    asked = []

    def load(path, progress=None, cancel=None):
        asked.append(path)
        if path == "Provider//broken":
            raise ConjunctionError("the search of this catalog is damaged")
        search = api.Search(name="mine", reference="JUICE", partners=("Solar Orbiter",), start="2024-01-01", stop="2026-01-01",
                            conditions=[api.radial_alignment(max=7)])
        return ConjunctionsApi.find(api, search, orbits=ORBITS)
    monkeypatch.setattr(api, "load", load, raising=False)
    monkeypatch.setattr(catalog, "paths", lambda: ["Provider//My project//mine", "Provider//broken", "Provider//CMEs"])
    return asked


def open_catalog(qtbot, panel, path):
    panel.open_catalog(path)
    qtbot.waitUntil(lambda: not panel.searching, timeout=5000)


def test_opening_a_catalog_shows_its_events_and_its_search(qtbot, panel, opened):
    open_catalog(qtbot, panel, "Provider//mine")
    form, results = panel.form, panel.results
    assert opened == ["Provider//mine"] and len(results.result.events) > 1
    assert form.reference.currentText() == "JUICE" and form.partners.names() == ["Solar Orbiter"]
    assert form.conditions[0].maximum.text() == "7" and not form.measured_wind.isChecked()
    assert results.save_bar.name.text() == "mine" and results.timeline.isVisible()


def test_an_opened_catalog_is_saved_where_it_was_unless_renamed(qtbot, panel, opened, monkeypatch):
    from sciqlop_conjunctions import catalog
    where = []
    monkeypatch.setattr(catalog, "save_result", lambda result, path=None, replace=False: where.append((path, result.search.name)) or "x")
    open_catalog(qtbot, panel, "Provider//mine")
    bar = panel.results.save_bar
    for name in ("mine", "other"):
        bar.name.setText(name)
        bar.save.click()
        qtbot.waitUntil(lambda: "Saved" in bar.message.text())
    assert where == [("Provider//mine", "mine"), (None, "other")]
    where.clear()
    fill(panel)
    search(qtbot, panel)
    bar.name.setText("mine")
    bar.save.click()
    qtbot.waitUntil(lambda: bool(where))
    assert where == [(None, "mine")], "a new search is not the opened catalog"


def test_a_catalog_that_cannot_be_opened_is_explained(qtbot, panel, opened):
    open_catalog(qtbot, panel, "Provider//broken")
    assert "damaged" in panel.message.text() and panel.results.result is None and panel.find_button.isVisible()


def test_catalogs_saved_here_are_offered_first(qtbot, panel, opened, saved):
    fill(panel)
    search(qtbot, panel)
    panel.results.save_bar.name.setText("mine")
    panel.results.save_bar.save.click()
    qtbot.waitUntil(lambda: "Saved" in panel.results.save_bar.message.text())
    menu = panel.open.menu()
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == ["Provider / mine", "Another catalog…"]
    menu.actions()[0].trigger()
    qtbot.waitUntil(lambda: opened == ["Provider//mine"] and not panel.searching)


def test_a_catalog_removed_since_is_not_offered(qtbot, panel, opened, monkeypatch):
    from sciqlop_conjunctions import catalog
    panel._saved.remember("Provider//mine")
    monkeypatch.setattr(catalog, "paths", lambda: ["Provider//CMEs"])
    panel.open.menu().aboutToShow.emit()
    assert [a.text() for a in panel.open.menu().actions() if not a.isSeparator()] == ["Another catalog…"]


def test_any_catalog_can_be_looked_for(qtbot, panel, opened):
    panel.open.menu().aboutToShow.emit()
    panel.open.menu().actions()[-1].trigger()
    qtbot.keyClicks(panel.chooser.search, "MINE project")
    qtbot.keyClick(panel.chooser.search, Qt.Key_Return)
    qtbot.waitUntil(lambda: opened == ["Provider//My project//mine"] and not panel.searching)


def test_only_some_events_can_be_ticked_at_once(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"), stop="2026-01-01")
    search(qtbot, panel)
    results = panel.results
    menu = results.tick.menu()
    menu.aboutToShow.emit()
    wanted = [i for i, e in enumerate(results.result.events) if e.partners == ("Solar Orbiter",)]
    assert 0 < len(wanted) < len(results.result.events)
    action = next(a for a in menu.actions() if a.text() == f"With Solar Orbiter ({len(wanted)})")
    results.table.item(0, 0).setCheckState(Qt.Unchecked)
    action.trigger()
    assert results.table.ticked() == wanted
    assert results.save_bar.save.text() == f"Save {len(wanted)} of {len(results.result.events)} events"
    assert results.timeline.ticked == set(wanted)


def test_there_is_nothing_to_choose_among_alike_events(qtbot, panel):
    fill(panel, start="2024-05-01", stop="2024-08-01")
    search(qtbot, panel)
    menu = panel.results.tick.menu()
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == [f"All ({panel.results.table.rowCount()})", "None"]


HTML = "<b>x</b><img src='file:///etc/hostname'>"


def test_the_text_of_a_catalog_from_someone_else_is_never_read_as_html(qtbot, panel, monkeypatch):
    from dataclasses import replace
    fill(panel, stop="2026-01-01")
    search(qtbot, panel)
    result = panel.results.result
    named = replace(result, warnings=(HTML,), search=result.search.model_copy(update={"during": f"Provider//{HTML}"}),
                    events=tuple(replace(e, partners=(HTML,), attributes=e.attributes) for e in result.events),
                    curves={HTML: next(iter(result.curves.values()))})
    panel.results.show_result(named, {c.id: c for c in BUILTIN})
    panel._say(HTML)
    panel.results.save_bar._say(HTML)
    results = panel.results
    for label in (results.title, results.notice, results.about, results.save_bar.message, panel.message):
        assert label.textFormat() == Qt.PlainText
    assert "<b>" not in results.table.item(0, 3).toolTip() and "&lt;b&gt;" in results.table.item(0, 3).toolTip()


@pytest.fixture
def slow_wind(qtbot, panel, api):
    """The events are found, and the measured wind is still being looked up."""
    from dataclasses import replace

    def measure(result, cancel=None):
        api.cancel = cancel
        assert api.go.wait(5)
        return replace(result, warnings=api.warnings, events=tuple(replace(e, attributes=e.attributes | api.measured) for e in result.events))
    api.with_measured_wind, api.warnings = measure, ()
    api.measured = {"reference_measured_fraction": 0.0, "partner_measured_wind_speed": 350.0, "partner_measured_fraction": 1.0}
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"), stop="2026-01-01")
    panel.form.measured_wind.setChecked(True)
    find = api.find
    api.find = lambda *a, **k: (find(*a, **k), api.go.clear())[0]
    qtbot.mouseClick(panel.find_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: panel.results.result is not None)
    yield panel.results
    api.go.set()


def test_the_events_are_shown_before_the_wind_is_known(panel, slow_wind):
    assert panel.searching and slow_wind.table.rowCount() > 2
    assert "wind" in panel.message.text() and panel.cancel_button.text() == "Skip"


def test_what_was_done_while_the_wind_was_looked_up_is_kept(qtbot, panel, api, slow_wind):
    table = slow_wind.table
    table.sortByColumn(2, Qt.DescendingOrder)
    table.select_event(1)
    slow_wind._tick([1, 2])
    slow_wind.save_bar.name.setText("Mine")
    columns = table.columnCount()
    api.go.set()
    qtbot.waitUntil(lambda: not panel.searching)
    assert table.columnCount() == columns + 1
    assert table.event_index() == 1 and table.ticked() == [1, 2] and slow_wind.save_bar.name.text() == "Mine"
    assert table.horizontalHeader().sortIndicatorSection() == 2
    assert table.horizontalHeader().sortIndicatorOrder() == Qt.DescendingOrder
    assert len(slow_wind.save_bar._result.events) == 2
    assert all("partner_measured_wind_speed" in e.attributes for e in slow_wind.save_bar._result.events)


def test_skipping_the_wind_keeps_the_events(qtbot, panel, api, slow_wind):
    qtbot.mouseClick(panel.cancel_button, Qt.LeftButton)
    assert api.cancel() and not panel.searching and slow_wind.table.rowCount() > 2
    assert panel.find_button.isVisible() and slow_wind.look_up_wind.isVisible()


def test_the_wind_can_be_looked_up_afterwards(qtbot, panel, api, slow_wind):
    qtbot.mouseClick(panel.cancel_button, Qt.LeftButton)
    api.go.set()
    searches = len(api.searches)
    qtbot.mouseClick(slow_wind.look_up_wind, Qt.LeftButton)
    qtbot.waitUntil(lambda: not panel.searching)
    assert len(api.searches) == searches and "partner_measured_wind_speed" in slow_wind.result.events[0].attributes
    assert not slow_wind.look_up_wind.isVisible()


def test_when_the_wind_cannot_be_had_the_events_stay_and_it_is_said(qtbot, panel, api, slow_wind):
    api.measured, api.warnings = {}, ("CDAWeb does not answer",)
    api.go.set()
    qtbot.waitUntil(lambda: not panel.searching)
    assert "CDAWeb does not answer" in slow_wind.notice.text() and slow_wind.table.rowCount() > 2
    assert slow_wind.look_up_wind.isVisible()


def test_a_bug_in_the_wind_does_not_take_the_events_away(qtbot, panel, api):
    def broken(result, cancel=None):
        raise RuntimeError("a bug")
    api.with_measured_wind = broken
    fill(panel)
    panel.form.measured_wind.setChecked(True)
    search(qtbot, panel)
    assert "a bug" in panel.message.text() and "events" in panel.message.text() and panel.results.table.rowCount() > 0


def test_every_button_fits_in_a_small_window(qtbot, panel):
    fill(panel, ("Solar Orbiter", "Parker Solar Probe"), stop="2026-01-01")
    search(qtbot, panel)
    result = panel.results
    assert result.tick.isVisible() and result.look_up_wind.isVisible() and result.view.isVisible() and result.show_in_plot.isVisible()
    assert result.minimumSizeHint().width() <= 620  # beside the form, in half of a wide screen


def test_a_lonely_curve_is_not_covered_by_its_name(qtbot, panel):
    fill(panel)
    search(qtbot, panel)
    assert not panel.results.curves.plots[0].legend().is_visible()
    fill(panel, ("Parker Solar Probe",))
    search(qtbot, panel)
    assert panel.results.curves.plots[0].legend().is_visible()


def test_each_partner_can_be_removed_on_its_line(qtbot, panel):
    partners = panel.form.partners
    for name in ("Solar Orbiter", "Parker Solar Probe"):
        partners.add(name)
    qtbot.mouseClick(partners.remove_buttons()["Solar Orbiter"], Qt.LeftButton)
    assert partners.names() == ["Parker Solar Probe"]
    assert "Parker Solar Probe" in partners.remove_buttons()["Parker Solar Probe"].accessibleName()


def test_the_delete_key_removes_the_selected_partners(qtbot, panel):
    partners = panel.form.partners
    partners.add("Solar Orbiter"), partners.add("Parker Solar Probe")
    partners._list.setCurrentRow(1)
    partners._list.setFocus()
    qtbot.keyClick(partners._list, Qt.Key_Delete)
    assert partners.names() == ["Solar Orbiter"]


def test_rare_options_are_folded_and_those_in_use_are_counted(qtbot, panel):
    form = panel.form
    assert form.merge_gap.isHidden() is False and not form.merge_gap.isVisible() and not form.during.isVisible()
    assert form.more.text() == "More options"
    qtbot.mouseClick(form.more, Qt.LeftButton)
    assert all(w.isVisible() for w in (form.during, form.merge_gap, form.min_duration, form.measured_wind))
    form.merge_gap.setValue(2)
    form.measured_wind.setChecked(True)
    assert form.more.text() == "More options (2 in use)"


def test_an_option_brought_back_by_a_search_is_counted(panel):
    fill(panel)
    asked = panel.form.search().model_copy(update={"during": "In memory//CMEs", "min_duration": 3600.0})
    panel.form.show_search(asked)
    assert panel.form.more.text() == "More options (2 in use)"


def test_a_condition_shows_its_first_sentence_and_the_rest_when_asked(panel):
    help = panel.form.conditions[0].help
    assert help.shown() == "Same direction seen from the Sun, latitude included."
    help.linkActivated.emit("more")
    assert help.shown() == RADIAL_ALIGNMENT.description
    help.linkActivated.emit("less")
    assert "170" not in help.shown()


def test_the_help_of_a_contributed_condition_is_not_read_as_html(qtbot):
    from sciqlop_conjunctions.form import ConditionBox
    box = ConditionBox(Condition("x.y", "Mine", HTML, "Angle", "deg", Limit(max=1), RADIAL_ALIGNMENT.evaluate))
    qtbot.addWidget(box)
    assert box.help.shown() == HTML and "<b>" not in box.help.text() and "<a" not in box.help.text()


def test_only_what_changes_the_result_is_said_at_once(qtbot, panel, found):
    from dataclasses import replace
    notes = ("JUICE: no orbit from 2020-12-25 to 2023-04-14", "Parker Solar Probe: no orbit from 2030-01-01 to 2030-12-25")
    lost = "could not get the orbit of Mars: 3DView does not answer"
    asked = found.result.search.model_copy(update={"partners": (*found.result.search.partners, "Mars")})
    panel.results.show_result(replace(found.result, search=asked, warnings=(lost, *notes)), {c.id: c for c in BUILTIN})
    assert found.notice.text() == lost and found.notes.text() == "2 notes"
    found.notes.click()
    assert found.notice.text() == "\n".join((lost, *notes)) and found.notes.text() == "Hide 2 notes"
    found.notes.click()
    assert found.notice.text() == lost


def test_a_single_note_needs_no_click(panel, found):
    from dataclasses import replace
    panel.results.show_result(replace(found.result, warnings=("JUICE: no orbit in 2020",)), {c.id: c for c in BUILTIN})
    assert found.notice.text() == "JUICE: no orbit in 2020" and not found.notes.isVisible()
    panel.results.show_result(replace(found.result, warnings=()), {c.id: c for c in BUILTIN})
    assert not found.notice.isVisible() and not found.notes.isVisible()


def test_short_titles_are_explained_and_copied_in_full(found):
    titles = [c.title for c in found.table.columns_shown]
    at = titles.index("Distances (AU)")
    full = "Distance to the Sun, reference and partner (AU)"
    assert full in found.table.horizontalHeaderItem(at).toolTip()
    found.save_bar.copy.click()
    assert QGuiApplication.clipboard().text().splitlines()[0].split("\t")[at] == full


def test_no_condition_makes_the_form_scroll_sideways(qtbot, panel):
    for condition in panel.form.offered_conditions():
        panel.form.add_condition(condition.id)
    panel.form.more.click()
    fill(panel)
    left = panel.find_button.parentWidget()
    margins = left.layout().contentsMargins()
    room = left.minimumWidth() - margins.left() - margins.right() - left.style().pixelMetric(QStyle.PM_ScrollBarExtent)
    qtbot.wait(50)  # for the new boxes to be laid out
    assert max(panel.form.minimumSizeHint().width(), *(box.minimumSizeHint().width() for box in panel.form.conditions)) <= room
