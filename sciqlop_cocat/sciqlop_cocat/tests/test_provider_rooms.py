import asyncio

import cocat_rs
import pytest

from SciQLop.components.catalogs import CatalogRegistry
from sciqlop_cocat import provider as provider_module
from sciqlop_cocat.provider import CocatRsProvider
from sciqlop_cocat.tests.conftest import HOUR, T0


class FakeSession:
    url = "https://h"

    def __init__(self, logins=(True,), rooms=()):
        self._logins = list(logins)
        self._rooms = list(rooms)
        self.login_calls = 0
        self.cookie = None

    async def login(self):
        self.login_calls += 1
        ok = self._logins.pop(0) if self._logins else True
        self.cookie = f"cookie{self.login_calls}" if ok else None
        return ok

    async def rooms(self):
        return self._rooms


class RecordingRoom:
    """A real offline room that records what would have gone to the server."""

    def __init__(self, room):
        self._room = room
        self.connected_with = None
        self.cookies = []

    def __getattr__(self, name):
        return getattr(self._room, name)

    def connect(self, url, cookie):
        self.connected_with = (url, cookie)

    def set_cookie(self, cookie):
        self.cookies.append(cookie)


ROOMS = [cocat_rs.RoomInfo("b", "Team", "member"), cocat_rs.RoomInfo("a", "Personal", "owner")]


@pytest.fixture
def opened(monkeypatch):
    rooms = {}

    def open_room(cache_dir, room_id):
        rooms[room_id] = RecordingRoom(cocat_rs.Room.open(cache_dir, room_id))
        return rooms[room_id]

    monkeypatch.setattr(provider_module, "open_room", open_room)
    yield rooms
    for r in rooms.values():
        r.close()


@pytest.fixture
def make_provider(qapp, tmp_path):
    made = []

    def make(session):
        p = CocatRsProvider(author="me", session=session, cache_dir=tmp_path / "cache")
        made.append(p)
        return p

    yield make
    for p in made:
        CatalogRegistry.instance()._forget_for_tests(p)


def run(coroutine):
    return asyncio.run(coroutine)


def test_connect_lists_rooms_with_personal_first(make_provider):
    p = make_provider(FakeSession(rooms=ROOMS))
    folders = []
    p.folder_added.connect(folders.append)
    assert run(p.connect()) is True
    assert folders == [["a"], ["b"]]
    assert p.folder_display_name(["a"]) == "Personal (default)"
    assert p.folder_display_name(["b"]) == "Team"
    assert [a.name for a in p.actions()] == ["Disconnect"]
    assert [a.name for a in p.folder_actions(["a"])] == ["Join"]


def test_connect_failure_emits_one_error_and_stays_disconnected(make_provider):
    p = make_provider(FakeSession(logins=[False]))
    errors = []
    p.error_occurred.connect(errors.append)
    assert run(p.connect()) is False
    assert len(errors) == 1 and [a.name for a in p.actions()] == ["Connect"]


def test_join_room_opens_local_copy_and_connects(make_provider, opened, tmp_path):
    seed = cocat_rs.Room.open(tmp_path / "cache", "a")
    seed.create_catalogue(name="kept", author="t")
    seed.close()
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        await p.join_room("a")
    run(go())
    assert [c.name for c in p.catalogs()] == ["kept"]
    assert opened["a"].connected_with == ("https://h", "cookie1")
    assert [a.name for a in p.folder_actions(["a"])] == ["Leave"]
    assert p.create_catalog("n").path == ["a"]


def test_leave_room_flushes_pending_ranges_first(make_provider, opened, tmp_path):
    from SciQLop.components.catalogs import CatalogEvent
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        await p.join_room("a")
    run(go())
    c = p.create_catalog("n", ["a"])
    p.add_event(c, CatalogEvent(uuid="e1", start=T0, stop=T0 + HOUR))
    p.events(c)[0].stop = T0 + 3 * HOUR
    p.leave_room("a")
    reopened = cocat_rs.Room.open(tmp_path / "cache", "a")
    assert reopened.event("e1").stop == T0 + 3 * HOUR
    reopened.close()
    assert p.catalogs() == []


def test_unauthorized_relogs_in_once_and_sets_cookie_on_rooms(make_provider, opened):
    session = FakeSession(rooms=ROOMS)
    p = make_provider(session)

    async def go():
        await p.connect()
        await p.join_room("a")
        await p.join_room("b")
        p.room_status_changed("a", "unauthorized")
        p.room_status_changed("b", "unauthorized")
        await p._relogin
    run(go())
    assert session.login_calls == 2
    assert opened["a"].cookies == ["cookie2"] and opened["b"].cookies == ["cookie2"]


def test_relogin_failure_emits_one_error(make_provider, opened):
    p = make_provider(FakeSession(logins=[True, False], rooms=ROOMS))
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        await p.join_room("a")
        p.room_status_changed("a", "unauthorized")
        await p._relogin
    run(go())
    assert len(errors) == 1 and opened["a"].cookies == []


def test_disconnect_leaves_rooms_and_folders(make_provider, opened):
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        await p.join_room("a")
    run(go())
    removed = []
    p.folder_removed.connect(removed.append)
    p.disconnect()
    assert p.catalogs() == [] and sorted(removed) == [["a"], ["b"]]
    assert [a.name for a in p.actions()] == ["Connect"]


def test_rooms_listing_failure_is_a_connect_failure(make_provider):
    session = FakeSession(rooms=ROOMS)

    async def broken():
        return None
    session.rooms = broken
    p = make_provider(session)
    errors = []
    p.error_occurred.connect(errors.append)
    assert run(p.connect()) is False
    assert len(errors) == 1 and [a.name for a in p.actions()] == ["Connect"]


def test_join_failure_reports_and_leaves_nothing_behind(make_provider, opened, monkeypatch):
    p = make_provider(FakeSession(rooms=ROOMS))
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        monkeypatch.setattr(RecordingRoom, "connect", lambda self, url, cookie: (_ for _ in ()).throw(RuntimeError("bad url")))
        await p.join_room("a")
    run(go())
    assert len(errors) == 1
    assert p._rooms == {} and p._listen_handles == {}
    assert [a.name for a in p.folder_actions(["a"])] == ["Join"]


def test_join_records_the_room_status_it_starts_with(make_provider, opened, monkeypatch):
    monkeypatch.setattr(RecordingRoom, "status", "connecting", raising=False)
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        await p.join_room("a")
    run(go())
    assert p.room_status("a") == "connecting"
