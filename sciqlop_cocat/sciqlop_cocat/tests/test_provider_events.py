import uuid as _uuid

import cocat_rs
import pytest

from SciQLop.components.catalogs import Capability, CatalogEvent

from sciqlop_cocat.tests.conftest import HOUR, T0


def _new_event(**meta):
    return CatalogEvent(uuid=str(_uuid.uuid4()), start=T0, stop=T0 + HOUR, meta=meta)


def _catalog_with_event(provider, **meta):
    c = provider.create_catalog("c", ["r"])
    ev = _new_event(**meta)
    provider.add_event(c, ev)
    return c, provider.events(c)[0]


def test_add_event_keeps_typed_fields_and_attributes(attached, room):
    c, wrapper = _catalog_with_event(attached, tags=["a"], rating=3, note="n")
    stored = room.event(wrapper.uuid)
    assert (stored.tags, stored.confidence, stored.attributes) == ({"a"}, 0.3, {"note": "n"})
    assert stored.author == "me"
    assert room.catalogue(c.uuid).event_arrays()["uuid"] == [wrapper.uuid]
    assert (wrapper.start, wrapper.stop) == (T0, T0 + HOUR)


def test_adding_an_event_already_in_the_room_links_it(attached, room):
    a, wrapper = _catalog_with_event(attached)
    b = attached.create_catalog("b", ["r"])
    attached.add_event(b, CatalogEvent(uuid=wrapper.uuid, start=T0, stop=T0 + HOUR))
    assert room.catalogue(b.uuid).event_arrays()["uuid"] == [wrapper.uuid]
    assert attached.events(b)[0] is wrapper


def test_remove_event_deletes_from_room(attached, room):
    c, wrapper = _catalog_with_event(attached)
    attached.remove_event(c, wrapper)
    assert attached.events(c) == []
    assert room.catalogue(c.uuid).event_arrays()["uuid"] == []
    assert room.event(wrapper.uuid).status == "deleted"
    assert [e.uuid for e in room.trash()] == [wrapper.uuid]


def test_remove_event_keeps_it_when_another_catalogue_holds_it(attached, room):
    a, wrapper = _catalog_with_event(attached)
    b = attached.create_catalog("b", ["r"])
    attached.add_event(b, CatalogEvent(uuid=wrapper.uuid, start=T0, stop=T0 + HOUR))
    attached.remove_event(a, wrapper)
    assert room.event(wrapper.uuid).uuid == wrapper.uuid
    assert room.catalogue(b.uuid).event_arrays()["uuid"] == [wrapper.uuid]


def test_remove_event_keeps_it_when_a_catalogue_not_yet_loaded_holds_it(attached, room):
    a, wrapper = _catalog_with_event(attached)
    unseen = room.create_catalogue(name="remote, not announced yet", author="other")
    unseen.add_events([wrapper.uuid])
    attached.remove_event(a, wrapper)
    assert room.event(wrapper.uuid).catalogues == [unseen.uuid]


def test_set_event_meta_updates_wrapper_and_room(attached, room, qtbot):
    c, wrapper = _catalog_with_event(attached)
    with qtbot.waitSignal(attached.event_meta_changed):
        attached.set_event_meta(c, wrapper, "k", 1)
    assert wrapper.meta["k"] == 1 and room.event(wrapper.uuid).attributes["k"] == 1
    attached.remove_event_meta(c, wrapper, "k")
    assert "k" not in wrapper.meta and "k" not in room.event(wrapper.uuid).attributes


def test_set_events_meta_writes_every_event(attached, room):
    c = attached.create_catalog("c", ["r"])
    for _ in range(3):
        attached.add_event(c, _new_event())
    attached.set_events_meta(c, attached.events(c), "k", 2)
    assert all(room.event(e.uuid).attributes["k"] == 2 for e in attached.events(c))


def test_range_edits_are_debounced_into_one_write(attached, room, qtbot):
    c, wrapper = _catalog_with_event(attached)
    for hours in (2, 3, 4):
        wrapper.stop = T0 + hours * HOUR
    assert room.event(wrapper.uuid).stop == T0 + HOUR
    qtbot.waitUntil(lambda: room.event(wrapper.uuid).stop == T0 + 4 * HOUR, timeout=2000)


def test_flush_ranges_writes_every_pending_event(attached, room):
    c = attached.create_catalog("c", ["r"])
    attached.add_event(c, _new_event())
    attached.add_event(c, _new_event())
    for e in attached.events(c):
        e.start = T0 - HOUR
    attached.flush_ranges()
    assert all(room.event(e.uuid).start == T0 - HOUR for e in attached.events(c))


def test_range_change_inside_remote_changes_is_not_queued(attached):
    c, wrapper = _catalog_with_event(attached)
    with attached.remote_changes():
        wrapper.apply_remote_range(T0, T0 + 5 * HOUR)
    assert wrapper.stop == T0 + 5 * HOUR
    assert attached._pending_ranges == {}


def test_detach_flushes_pending_ranges(attached, room):
    c, wrapper = _catalog_with_event(attached)
    wrapper.stop = T0 + 7 * HOUR
    attached.detach_room("r")
    assert room.event(wrapper.uuid).stop == T0 + 7 * HOUR


def test_edits_on_an_event_deleted_remotely_do_not_raise(attached, room):
    c, wrapper = _catalog_with_event(attached)
    room.event(wrapper.uuid).delete()  # a remote delete whose listener call has not run yet
    attached.set_event_meta(c, wrapper, "k", 1)
    assert "k" not in wrapper.meta
    attached.remove_event_meta(c, wrapper, "k")
    attached.remove_event(c, wrapper)
    assert attached.events(c) == []


def _smart(provider, room, name="smart", tag="s"):
    cocat_cat = room.create_catalogue(name=name, author="other")
    cocat_cat.rule = {"merge": {"filter": {"all": True}, "where": {"contains": ["tags", tag]}}, "gap": 0}
    return provider._wrap_catalogue("r", cocat_cat)


def test_smart_catalogue_shows_derived_intervals_read_only(attached, room):
    c = attached.create_catalog("plain", ["r"])
    attached.add_event(c, _new_event(tags=["s"]))
    attached.add_event(c, CatalogEvent(uuid=str(_uuid.uuid4()), start=T0 + HOUR / 2, stop=T0 + 2 * HOUR,
                                       meta={"tags": ["s"]}))
    smart = _smart(attached, room)
    [merged] = attached.events(smart)
    assert (merged.start, merged.stop) == (T0, T0 + 2 * HOUR)
    assert attached.capabilities(smart) & {Capability.EDIT_EVENTS, Capability.CREATE_EVENTS,
                                           Capability.DELETE_EVENTS} == set()
    assert Capability.EDIT_EVENTS in attached.capabilities(c)
    attached.set_event_meta(smart, merged, "k", 1)
    merged.stop = T0 + 5 * HOUR
    attached.flush_ranges()
    assert "k" not in merged.meta


def test_smart_catalogue_follows_local_edits(attached, room, qtbot):
    smart = _smart(attached, room)
    assert attached.events(smart) == []
    c = attached.create_catalog("plain", ["r"])
    attached.add_event(c, _new_event(tags=["s"]))
    qtbot.waitUntil(lambda: len(attached.events(smart)) == 1)


def test_a_smart_catalogue_reuses_the_intervals_it_already_shows(attached, room, qtbot):
    """A smart catalogue over public ones holds thousands of rows: one new QObject each per read is too many."""
    c = attached.create_catalog("plain", ["r"])
    attached.add_event(c, _new_event(tags=["s"]))
    smart = _smart(attached, room)
    [first] = attached.events(smart)
    attached.add_event(c, CatalogEvent(uuid=str(_uuid.uuid4()), start=T0 + 10 * HOUR, stop=T0 + 11 * HOUR,
                                       meta={"tags": ["s"]}))
    qtbot.waitUntil(lambda: len(attached.events(smart)) == 2)
    assert attached.events(smart)[0] is first
