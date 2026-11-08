"""Two providers sync through a real local cocat-server.

Run with: COCAT_SERVER=<path to a cocat-server binary> pytest -m live sciqlop_cocat
"""
import asyncio
import os
import socket
import subprocess
import time
import uuid

import pytest

from SciQLop.components.catalogs import CatalogEvent, CatalogRegistry
from sciqlop_cocat.provider import CocatRsProvider
from sciqlop_cocat.session import Session
from sciqlop_cocat.tests.conftest import HOUR, T0

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get("COCAT_SERVER"), reason="COCAT_SERVER is not set"),
]

EMAIL = "scientist@example.org"
PASSWORD = "hunter2"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.02)
    raise TimeoutError(f"cocat-server did not listen on {port}")


@pytest.fixture
def server(tmp_path):
    binary = os.environ["COCAT_SERVER"]
    database = str(tmp_path / "cocat.db")
    updates = tmp_path / "updates"
    updates.mkdir()
    room_id = str(uuid.uuid4())

    def run(*arguments):
        subprocess.run([binary, *arguments, "--db_path", database], check=True, capture_output=True)

    run("create-user", "--email", EMAIL, "--password", PASSWORD)
    run("create-room", "--owner", EMAIL, "--room-id", room_id, "--name", "Personal")
    port = _free_port()
    process = subprocess.Popen(
        [binary, "serve", "--host", "127.0.0.1", "--port", str(port),
         "--update_dir", str(updates), "--db_path", database],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_for_port(port)
        yield f"http://127.0.0.1:{port}", room_id
    finally:
        process.terminate()
        process.wait(timeout=15)


async def _until(condition, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not met in time")
        await asyncio.sleep(0.05)


def _named(provider, name):
    return next((c for c in provider.catalogs() if c.name == name), None)


def test_two_providers_see_each_other(qapp, server, tmp_path):
    url, room_id = server
    providers = [CocatRsProvider(author=EMAIL, session=Session(url, lambda: (EMAIL, PASSWORD)),
                                 cache_dir=tmp_path / name) for name in ("a", "b")]
    a, b = providers

    async def scenario():
        for p in providers:
            assert await p.connect()
            await p.join_room(room_id)
        await _until(lambda: all(p.room_status(room_id) == "synced" for p in providers))

        mine = a.create_catalog("shared", [room_id])
        a.add_event(mine, CatalogEvent(uuid=str(uuid.uuid4()), start=T0, stop=T0 + HOUR))
        await _until(lambda: _named(b, "shared") is not None and len(b.events(_named(b, "shared"))) == 1)

        a.events(mine)[0].stop = T0 + 3 * HOUR
        a.flush_ranges()
        await _until(lambda: b.events(_named(b, "shared"))[0].stop == T0 + 3 * HOUR)

        b.rename_catalog(_named(b, "shared"), "renamed")
        await _until(lambda: mine.name == "renamed")

        for p in providers:
            await p.close()

    try:
        asyncio.run(scenario())
    finally:
        for p in providers:
            CatalogRegistry.instance()._forget_for_tests(p)


def test_joining_a_room_shows_what_the_server_already_holds(qapp, server, tmp_path):
    url, room_id = server
    seed = CocatRsProvider(author=EMAIL, session=Session(url, lambda: (EMAIL, PASSWORD)),
                           cache_dir=tmp_path / "seed")
    late = CocatRsProvider(author=EMAIL, session=Session(url, lambda: (EMAIL, PASSWORD)),
                           cache_dir=tmp_path / "late")

    async def scenario():
        assert await seed.connect()
        await seed.join_room(room_id)
        await _until(lambda: seed.room_status(room_id) == "synced")
        catalog = seed.create_catalog("already there", [room_id])
        seed.add_event(catalog, CatalogEvent(uuid=str(uuid.uuid4()), start=T0, stop=T0 + HOUR))
        await asyncio.sleep(0.5)
        await seed.close()

        assert await late.connect()
        await late.join_room(room_id)
        await _until(lambda: _named(late, "already there") is not None
                     and len(late.events(_named(late, "already there"))) == 1)
        await late.close()

    try:
        asyncio.run(scenario())
    finally:
        for p in (seed, late):
            CatalogRegistry.instance()._forget_for_tests(p)


def test_a_new_project_can_be_shared_by_link(qapp, server, tmp_path):
    from sciqlop_cocat.sharing import ProjectSharing
    url, _ = server
    session = Session(url, lambda: (EMAIL, PASSWORD))
    provider = CocatRsProvider(author=EMAIL, session=session, cache_dir=tmp_path / "cache")

    async def scenario():
        assert await provider.connect()
        info = await provider.create_project("Shared from SciQLop")
        assert info is not None and info.role == "owner"
        await _until(lambda: provider.room_status(info.id) == "synced")
        sharing = ProjectSharing(session, info.id)
        state = await sharing.load()
        assert state.can_manage and [(m["email"], m["role"]) for m in state.members] == [(EMAIL, "owner")]
        created = await sharing.invite("viewer", "")
        assert "/ui/invitation#" in created["link"]
        [invitation] = (await sharing.load()).invitations
        await sharing.revoke(invitation["id"])
        assert (await sharing.load()).invitations == []
        assert state.editors_can_share is True
        await sharing.set_editors_can_share(False)
        assert (await sharing.load()).editors_can_share is False
        await provider.close()

    asyncio.run(scenario())
