import asyncio

import pytest

from SciQLop.components.catalogs import CatalogEvent, CatalogRegistry
from SciQLop.components.catalogs.backend.provider import NodeType
from sciqlop_cocat import provider as provider_module
from sciqlop_cocat.local import LocalProvider
from sciqlop_cocat.tests.conftest import HOUR, T0


@pytest.fixture
def make_local(qapp, tmp_path):
    made = []

    def make():
        p = LocalProvider(cache_dir=tmp_path / "local")
        made.append(p)
        asyncio.run(p.connect())
        return p

    yield make
    for p in made:
        asyncio.run(p.close())
        CatalogRegistry.instance()._forget_for_tests(p)


def test_a_first_start_makes_one_local_project(make_local):
    p = make_local()
    [project] = p._room_infos.values()
    assert project.name == "Local" and p.folder_display_name([project.id]) == "Local (default)"
    assert p.create_catalog("shocks").path == [project.id]


def test_catalogues_survive_a_restart(make_local):
    p = make_local()
    catalog = p.create_catalog("shocks")
    p.add_event(catalog, CatalogEvent(uuid="e1", start=T0, stop=T0 + HOUR))
    asyncio.run(p.close())
    again = make_local()
    [kept] = again.catalogs()
    assert kept.name == "shocks" and len(again.events(kept)) == 1
    assert list(again._room_infos) == list(p._room_infos)


def test_a_new_local_project_is_kept(make_local, monkeypatch):
    p = make_local()
    monkeypatch.setattr(provider_module, "ask_project_name", lambda: "Thesis")
    [new] = [a for a in p.actions() if a.name == "New local project…"]

    async def go():
        new.callback(None)
        for _ in range(5):
            await asyncio.sleep(0)
    asyncio.run(go())
    names = sorted(i.name for i in p._room_infos.values())
    assert names == ["Local", "Thesis"]


def test_only_local_actions_are_offered(make_local):
    p = make_local()
    [project_id] = p._room_infos
    catalog = p.create_catalog("shocks")
    assert [a.name for a in p.actions()] == ["New local project…"]
    assert [a.name for a in p.folder_actions([project_id])][:1] == ["Import…"]
    assert "Sharing…" not in [a.name for a in p.folder_actions([project_id])]
    assert [a.name for a in p.actions(catalog)] == ["Export…"]
    assert p.node_icon(NodeType.FOLDER, [project_id]) is None
    assert p.name == "Local (cocat-rs)"
