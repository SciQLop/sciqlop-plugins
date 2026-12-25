"""The shortcut for the same CMEs, and the list chosen for each spacecraft."""
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("SciQLop")

from PySide6.QtCore import Qt

from sciqlop_conjunctions.cme import SAME_CME
from sciqlop_conjunctions.conditions import RADIAL_ALIGNMENT

from .test_cme import LISTS, ORBITS, at, save
from .test_catalog import provider  # noqa: F401
from .test_panel import MockApi, search

COVERAGE = tuple(datetime(y, 1, 1, tzinfo=timezone.utc) for y in (2010, 2030))


class CmeApi(MockApi):
    def __init__(self):
        super().__init__()
        self.known = {body: COVERAGE for body in ORBITS}

    def find(self, search, orbits=None, progress=None, cancel=None):
        self.searches.append(search)
        return super(MockApi, self).find(search, orbits=ORBITS, progress=progress)


@pytest.fixture
def panel(qtbot, provider):  # noqa: F811
    from sciqlop_conjunctions.panel import ConjunctionsPanel
    p = ConjunctionsPanel(CmeApi())
    qtbot.addWidget(p)
    p.resize(1200, 800)
    p.show()
    return p


def ask(qtbot, panel):
    qtbot.mouseClick(panel.same_cme_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not panel.searching, timeout=8000)


def conditions(panel):
    return [box.condition.id for box in panel.form.conditions]


def test_a_reference_is_enough(qtbot, panel):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    panel.form.reference.setEditText("Solar Orbiter")
    ask(qtbot, panel)
    asked, = panel._api.searches
    assert asked.partners == ("WIND",) and conditions(panel) == [SAME_CME.id]
    assert len(panel.results.result.events) == 1
    assert (asked.start, asked.stop) == (at(24 * 4), at(24 * 5))  # what both lists cover, in whole days


def test_the_partners_and_dates_already_chosen_are_kept(qtbot, panel):
    save("Solar Orbiter", (100, 117), (900, 920))
    save("Wind", (143, 170), (943, 960))
    save("STEREO-A", (143, 170))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.partners.add("WIND")
    panel.form.set_period(at(24 * 3), at(24 * 10))
    ask(qtbot, panel)
    asked, = panel._api.searches
    assert asked.partners == ("WIND",) and (asked.start, asked.stop) == (at(24 * 3), at(24 * 10))


def test_dates_without_any_list_become_the_last_years_covered(qtbot, panel):
    save("Solar Orbiter", (0, 10), (24 * 1500, 24 * 1500 + 10))
    save("Wind", (0, 10), (24 * 1600, 24 * 1600 + 10))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.set_period(at(24 * 3000), at(24 * 3100))
    ask(qtbot, panel)
    asked, = panel._api.searches
    assert asked.stop == at(24 * 1501) and asked.stop - asked.start == timedelta(days=730)


def test_conditions_added_to_it_are_kept(qtbot, panel):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.add_condition(SAME_CME.id)
    ask(qtbot, panel)
    assert conditions(panel) == [RADIAL_ALIGNMENT.id, SAME_CME.id]


def test_without_a_reference_it_asks_for_one(qtbot, panel):
    ask(qtbot, panel)
    assert panel._api.searches == [] and "reference" in panel.message.text()


def test_without_a_list_it_says_how_to_get_one(qtbot, panel):
    panel.form.reference.setEditText("JUICE")
    before = conditions(panel)
    ask(qtbot, panel)
    assert panel._api.searches == [] and "Sign in" in panel.message.text() and conditions(panel) == before


def test_no_other_spacecraft_with_a_list_is_said(qtbot, panel):
    save("Solar Orbiter", (100, 117))
    panel.form.reference.setEditText("Solar Orbiter")
    ask(qtbot, panel)
    assert panel._api.searches == [] and "No partner has a list of CMEs" in panel.message.text()


def lists(panel):
    box = next(b for b in panel.form.conditions if b.condition.id == SAME_CME.id)
    return box.field("catalogs")


def test_the_list_of_each_spacecraft_is_shown_and_follows_the_choice(panel):
    save("Solar Orbiter", (100, 117))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.add_condition(SAME_CME.id)
    assert list(lists(panel).fields) == ["Solar Orbiter"]
    panel.form.partners.add("JUICE")
    fields = lists(panel).fields
    assert [(body, f.button._full) for body, f in fields.items()] == [("Solar Orbiter", "ICMECAT"), ("JUICE", "Choose a list")]
    panel.form.partners.clear()
    assert list(lists(panel).fields) == ["Solar Orbiter"]


def test_a_list_of_mine_is_used_and_comes_back(qtbot, panel):
    save("Solar Orbiter", (100, 117))
    mine = save("In memory//mine", (135, 150))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.partners.add("JUICE")
    panel.form.set_period(at(0), at(400))
    panel.form.add_condition(SAME_CME.id)
    panel.form._remove_condition(panel.form.conditions[0])
    lists(panel).fields["JUICE"].choose(mine)
    search(qtbot, panel)
    asked, = panel._api.searches
    assert asked.conditions[0].params["catalogs"] == {"JUICE": mine} and len(panel.results.result.events) == 1
    panel.form.partners.clear()
    panel.form.show_search(asked)
    assert panel.form.search().conditions == asked.conditions


def test_the_choice_survives_another_partner(panel):
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.add_condition(SAME_CME.id)
    lists(panel).fields["Solar Orbiter"].choose(LISTS + "x")
    panel.form.partners.add("WIND")
    assert panel.form.search().conditions[-1].params["catalogs"] == {"Solar Orbiter": LISTS + "x"}


def test_a_spacecraft_whose_list_ends_before_is_not_added(qtbot, panel):
    save("Solar Orbiter", (100, 117), (24 * 1000, 24 * 1000 + 9))
    save("Wind", (143, 170), (24 * 1001, 24 * 1001 + 9))
    save("STEREO-A", (143, 170))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.set_period(at(24 * 900), at(24 * 1002))
    ask(qtbot, panel)
    assert panel._api.searches[0].partners == ("WIND",)


def test_the_names_of_the_lists_can_be_read(qtbot, panel):
    save("Solar Orbiter", (100, 117))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.partners.add("JUICE")
    panel.form.add_condition(SAME_CME.id)
    qtbot.waitUntil(lambda: lists(panel).fields["JUICE"].button.width() > 0)
    qtbot.wait(50)
    assert all(f.button.text() == f.button._full for f in lists(panel).fields.values())


def pick(qtbot, panel, path):
    qtbot.mouseClick(panel.other_list_button, Qt.LeftButton)
    panel.chooser.chosen.emit(path)
    panel.chooser.close()
    qtbot.waitUntil(lambda: not panel.searching, timeout=8000)


def test_the_list_of_the_reference_can_be_chosen(qtbot, panel):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    mine = save("In memory//mine", (104, 120))
    panel.form.reference.setEditText("Solar Orbiter")
    pick(qtbot, panel, mine)
    asked, = panel._api.searches
    assert asked.conditions[0].params["catalogs"] == {"Solar Orbiter": mine}
    assert [e.start for e in panel.results.result.events] == [at(104)]
    assert lists(panel).fields["Solar Orbiter"].path() == mine
    ask(qtbot, panel)
    assert panel._api.searches[1].conditions == asked.conditions


def test_a_reference_without_a_usual_list_can_be_used(qtbot, panel):
    save("Wind", (143, 170))
    mine = save("In memory//mine", (120, 135))
    panel.form.reference.setEditText("JUICE")
    ask(qtbot, panel)
    assert panel.other_list_button.text().rstrip("…") in panel.message.text()
    pick(qtbot, panel, mine)
    assert panel._api.searches[0].reference == "JUICE" and len(panel.results.result.events) == 1


def test_choosing_a_list_needs_a_reference(qtbot, panel):
    qtbot.mouseClick(panel.other_list_button, Qt.LeftButton)
    assert "reference" in panel.message.text() and panel.chooser is None


def test_the_choices_for_the_partners_are_kept(qtbot, panel):
    ours, theirs = save("In memory//ours", (100, 117)), save("In memory//theirs", (135, 150))
    panel.form.reference.setEditText("Solar Orbiter")
    panel.form.partners.add("JUICE")
    panel.form.add_condition(SAME_CME.id)
    lists(panel).fields["JUICE"].choose(theirs)
    pick(qtbot, panel, ours)
    assert panel._api.searches[0].conditions[-1].params["catalogs"] == {"Solar Orbiter": ours, "JUICE": theirs}


def test_a_list_that_cannot_be_used_changes_nothing(qtbot, panel):
    save("Wind", (143, 170))
    panel.form.reference.setEditText("Solar Orbiter")
    before = conditions(panel)
    pick(qtbot, panel, "In memory//gone")
    assert panel._api.searches == [] and "gone" in panel.message.text() and conditions(panel) == before
