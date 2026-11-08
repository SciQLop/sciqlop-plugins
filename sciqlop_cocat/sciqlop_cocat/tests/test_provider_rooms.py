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

    def credentials(self):
        return ("u", "p")

    async def login(self):
        self.login_calls += 1
        ok = self._logins.pop(0) if self._logins else True
        self.cookie = f"cookie{self.login_calls}" if ok else None
        return ok

    async def projects(self):
        return self._rooms

    async def call(self, function, *args):
        if function is cocat_rs.create_project:
            if args[0] == "refused":
                raise cocat_rs.Forbidden("no")
            return cocat_rs.ProjectInfo("new-id", args[0], "owner")
        raise AssertionError(f"unexpected server call {function}")


class RecordingRoom:
    """A real offline room that records what would have gone to the server."""

    def __init__(self, room):
        self._room = room
        self.connected_with = None

    def __getattr__(self, name):
        return getattr(self._room, name)

    def connect(self, url, cookie, credentials=None):
        self.connected_with = (url, cookie, credentials)


ROOMS = [cocat_rs.ProjectInfo("b", "Team", "viewer"),
         cocat_rs.ProjectInfo("a", "My catalogues", "owner", personal=True)]


@pytest.fixture
def opened(monkeypatch):
    rooms = {}

    def open_room(cache_dir, room_id):
        rooms[room_id] = RecordingRoom(cocat_rs.Project.open(cache_dir, room_id))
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
    assert p.folder_display_name(["a"]) == "My catalogues (default)"
    assert p.folder_display_name(["b"]) == "Team (read-only)"
    assert [a.name for a in p.actions()] == ["Disconnect", "New project…", "Open CoCat in browser"]
    assert [a.name for a in p.folder_actions(["a"])] == ["Join", "Sharing…", "Open in browser"]


def test_the_own_project_is_the_default_whatever_its_name(make_provider):
    p = make_provider(FakeSession(rooms=[cocat_rs.ProjectInfo("b", "Personal", "owner"),
                                         cocat_rs.ProjectInfo("a", "Renamed", "owner", personal=True)]))
    run(p.connect())
    assert p.folder_display_name(["a"]) == "Renamed (default)"
    assert p.folder_display_name(["b"]) == "Personal"


def test_without_an_own_project_the_first_one_is_the_default(make_provider):
    p = make_provider(FakeSession(rooms=[cocat_rs.ProjectInfo("b", "Team", "editor"),
                                         cocat_rs.ProjectInfo("c", "Other", "editor")]))
    run(p.connect())
    assert p.folder_display_name(["b"]) == "Team (default)"
    assert p.folder_display_name(["c"]) == "Other"


def test_connect_failure_emits_one_error_and_stays_disconnected(make_provider):
    p = make_provider(FakeSession(logins=[False]))
    errors = []
    p.error_occurred.connect(errors.append)
    assert run(p.connect()) is False
    assert len(errors) == 1 and [a.name for a in p.actions()] == ["Connect", "Open CoCat in browser"]


def test_join_room_opens_local_copy_and_connects(make_provider, opened, tmp_path):
    seed = cocat_rs.Project.open(tmp_path / "cache", "a")
    seed.create_catalogue(name="kept", author="t")
    seed.close()
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        await p.join_room("a")
    run(go())
    assert [c.name for c in p.catalogs()] == ["kept"]
    assert opened["a"].connected_with == ("https://h", "cookie1", ("u", "p"))
    assert [a.name for a in p.folder_actions(["a"])] == ["Leave", "Sharing…", "Open in browser"]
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
    reopened = cocat_rs.Project.open(tmp_path / "cache", "a")
    assert reopened.event("e1").stop == T0 + 3 * HOUR
    reopened.close()
    assert p.catalogs() == []


def test_unauthorized_is_reported_once_per_room_without_logging_in_again(make_provider, opened):
    session = FakeSession(rooms=ROOMS)
    p = make_provider(session)
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        await p.join_room("a")
        p.room_status_changed("a", "unauthorized")
        p.room_status_changed("a", "unauthorized")
    run(go())
    assert session.login_calls == 1 and len(errors) == 1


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
    assert [a.name for a in p.actions()] == ["Connect", "Open CoCat in browser"]


def test_projects_listing_failure_is_a_connect_failure(make_provider):
    session = FakeSession(rooms=ROOMS)

    async def broken():
        return None
    session.projects = broken
    p = make_provider(session)
    errors = []
    p.error_occurred.connect(errors.append)
    assert run(p.connect()) is False
    assert len(errors) == 1 and [a.name for a in p.actions()] == ["Connect", "Open CoCat in browser"]


def test_join_failure_reports_and_leaves_nothing_behind(make_provider, opened, monkeypatch):
    p = make_provider(FakeSession(rooms=ROOMS))
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        monkeypatch.setattr(RecordingRoom, "connect", lambda self, url, cookie, credentials=None: (_ for _ in ()).throw(RuntimeError("bad url")))
        await p.join_room("a")
    run(go())
    assert len(errors) == 1
    assert p._rooms == {} and p._listen_handles == {}
    assert [a.name for a in p.folder_actions(["a"])] == ["Join", "Sharing…", "Open in browser"]


def test_join_records_the_status_the_listener_reports_first(make_provider, opened):
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        await p.join_room("a")
        await asyncio.sleep(0.05)
    run(go())
    assert p.room_status("a") == opened["a"].status


def test_a_room_that_never_syncs_is_reported_once(make_provider, opened, monkeypatch, qtbot):
    monkeypatch.setattr(provider_module, "SYNC_STALL_MS", 50)
    p = make_provider(FakeSession(rooms=ROOMS))
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        await p.join_room("a")
    run(go())
    qtbot.waitUntil(lambda: len(errors) == 1)
    assert "My catalogues" in errors[0]
    qtbot.wait(150)
    assert len(errors) == 1


def test_no_stall_report_for_a_room_that_synced_or_was_left(make_provider, opened, monkeypatch, qtbot):
    monkeypatch.setattr(provider_module, "SYNC_STALL_MS", 50)
    p = make_provider(FakeSession(rooms=ROOMS))
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        await p.join_room("a")
        await p.join_room("b")
    run(go())
    p.room_status_changed("a", "synced")
    p.leave_room("b")
    qtbot.wait(150)
    assert errors == []


def _joined(make_provider, *room_ids):
    p = make_provider(FakeSession(rooms=ROOMS))

    async def go():
        await p.connect()
        for room_id in room_ids:
            await p.join_room(room_id)
    run(go())
    return p


def _seed(tmp_path, room_id, name):
    seed = cocat_rs.Project.open(tmp_path / "cache", room_id)
    seed.create_catalogue(name=name, author="t")
    seed.close()


def test_a_viewer_project_is_read_only(make_provider, opened, tmp_path):
    _seed(tmp_path, "a", "mine")
    _seed(tmp_path, "b", "shared")
    p = _joined(make_provider, "a", "b")
    by_name = {c.name: c for c in p.catalogs()}
    assert p.capabilities(by_name["shared"]) == set()
    assert p.capabilities(by_name["mine"]) == set(provider_module.CAPABILITIES)
    assert p.capabilities() == set(provider_module.CAPABILITIES)


def test_no_catalogue_can_be_created_when_only_viewer_projects_are_joined(make_provider, opened):
    p = _joined(make_provider, "b")
    assert p.capabilities() == set()
    with pytest.raises(PermissionError):
        p.create_catalog("n")
    with pytest.raises(PermissionError):
        p.create_catalog("n", ["b"])


def test_a_new_catalogue_skips_a_read_only_default(make_provider, opened):
    p = make_provider(FakeSession(rooms=[cocat_rs.ProjectInfo("v", "Shared", "viewer", personal=True),
                                         cocat_rs.ProjectInfo("e", "Team", "editor")]))

    async def go():
        await p.connect()
        await p.join_room("v")
        await p.join_room("e")
    run(go())
    assert p.create_catalog("n").path == ["e"]


def test_a_project_and_the_web_app_open_in_the_browser(make_provider, monkeypatch):
    urls = []
    monkeypatch.setattr(provider_module, "open_url", urls.append)
    session = FakeSession(rooms=[cocat_rs.ProjectInfo("Bepi MSA", "Bepi MSA", "editor")])
    session.url = "https://h/cocat-dev/"
    p = make_provider(session)
    run(p.connect())
    [project] = [a for a in p.folder_actions(["Bepi MSA"]) if a.name == "Open in browser"]
    project.callback(["Bepi MSA"])
    [home] = [a for a in p.actions() if a.name == "Open CoCat in browser"]
    home.callback(None)
    assert urls == ["https://h/cocat-dev/ui/rooms/Bepi%20MSA/browse", "https://h/cocat-dev/ui/"]


def test_sharing_opens_the_dialog_for_that_project(make_provider, monkeypatch):
    shown = []
    monkeypatch.setattr(provider_module, "show_sharing_dialog", lambda *args, **kw: shown.append(args))
    p = make_provider(FakeSession(rooms=ROOMS))
    run(p.connect())
    [sharing] = [a for a in p.folder_actions(["b"]) if a.name == "Sharing…"]
    sharing.callback(["b"])
    [(session, project_id, name, url, opener, _parent)] = shown
    assert (project_id, name, url) == ("b", "Team", "https://h/ui/rooms/b/browse#share")
    assert opener is provider_module.open_url


def test_a_new_project_is_listed_and_joined(make_provider, opened):
    p = make_provider(FakeSession(rooms=ROOMS))
    folders = []
    p.folder_added.connect(folders.append)

    async def go():
        await p.connect()
        return await p.create_project("Fresh")
    info = run(go())
    assert info.id == "new-id" and ["new-id"] in folders
    assert "new-id" in opened and p.folder_display_name(["new-id"]) == "Fresh"
    assert p.create_catalog("c", ["new-id"]).path == ["new-id"]


def test_a_refused_new_project_is_reported(make_provider, opened):
    p = make_provider(FakeSession(rooms=ROOMS))
    errors = []
    p.error_occurred.connect(errors.append)

    async def go():
        await p.connect()
        return await p.create_project("refused")
    assert run(go()) is None
    assert len(errors) == 1 and "refused" in errors[0]
