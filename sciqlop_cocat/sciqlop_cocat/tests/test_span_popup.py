"""SciQLop's event editor (the plot panel's span menu) on cocat-rs catalogues."""
import cocat_rs
import pytest

from SciQLop.components.catalogs import CatalogEvent
from sciqlop_cocat.tests.conftest import HOUR, T0
from sciqlop_cocat.tests.test_provider_rooms import FakeSession, make_provider, opened, run  # noqa: F401

event_editor = pytest.importorskip("SciQLop.components.catalogs.ui.event_editor")

PROJECTS = [cocat_rs.ProjectInfo("a", "Mine", "owner", personal=True),
            cocat_rs.ProjectInfo("b", "Team", "viewer")]


@pytest.fixture
def provider(make_provider):
    p = make_provider(FakeSession(rooms=PROJECTS))
    run(p.connect())
    return p


def editor_for(qtbot, catalog, event):
    editor = event_editor.EventEditor(catalog, event)
    qtbot.addWidget(editor)
    return editor


def an_event(p, project):
    catalog = p.create_catalog("shocks", [project])
    p.add_event(catalog, CatalogEvent(uuid="e1", start=T0, stop=T0 + HOUR,
                                     meta={"label": "shock", "tags": ["s"], "speed": 420.0}))
    return catalog, p.events(catalog)[0]


def test_an_edit_is_stored_in_the_project(qtbot, provider, opened):
    editor = editor_for(qtbot, *an_event(provider, "a"))
    assert editor.label_edit.isEnabled()
    editor.label_edit.setText("bow shock")
    editor.save_button.click()
    assert opened["a"].event("e1").attributes["label"] == "bow shock"


def test_a_removed_attribute_is_removed_from_the_project(qtbot, provider, opened):
    editor = editor_for(qtbot, *an_event(provider, "a"))
    editor.remove_button("speed").click()
    editor.save_button.click()
    assert "speed" not in opened["a"].event("e1").attributes


def test_the_editor_is_read_only_in_a_viewer_project(qtbot, provider, opened):
    catalog, event = an_event(provider, "a")
    opened["a"].role = "viewer"  # as when an owner demotes the person
    provider.room_status_changed("a", "synced")
    assert not editor_for(qtbot, catalog, event).label_edit.isEnabled()


def test_the_editor_is_read_only_for_a_smart_catalogue(qtbot, provider, opened):
    an_event(provider, "a")
    smart = opened["a"].create_catalogue(name="all", author="me")
    smart.rule = {"filter": {"all": True}, "where": {"contains": ["tags", "s"]}}
    provider._rewrap_room("a")
    catalog = next(c for c in provider.catalogs() if c.uuid == smart.uuid)
    [event] = provider.events(catalog)
    assert not editor_for(qtbot, catalog, event).label_edit.isEnabled()


def test_a_new_start_is_stored_in_the_project(qtbot, provider, opened):
    editor = editor_for(qtbot, *an_event(provider, "a"))
    later = T0 + HOUR / 2
    editor.start_edit.setDateTime(event_editor._utc(later))
    editor.save_button.click()
    provider.flush_ranges()  # the plugin batches range edits for 100 ms
    assert opened["a"].event("e1").range[0] == later
