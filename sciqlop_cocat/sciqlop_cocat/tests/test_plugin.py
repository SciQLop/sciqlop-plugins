import asyncio
from types import SimpleNamespace

import pytest

from SciQLop.components.catalogs import CatalogRegistry
from sciqlop_cocat import plugin as plugin_module
from sciqlop_cocat.plugin import builtin_plugin_enabled


def _plugins(**entries):
    return SimpleNamespace(plugins={k: SimpleNamespace(enabled=v) for k, v in entries.items()})


def test_builtin_plugin_enabled():
    assert builtin_plugin_enabled(_plugins()) is False
    assert builtin_plugin_enabled(_plugins(collaborative_catalogs=False)) is False
    assert builtin_plugin_enabled(_plugins(collaborative_catalogs=True)) is True


@pytest.fixture
def loaded(qapp, monkeypatch, tmp_path):
    def load(builtin_enabled):
        monkeypatch.setattr(plugin_module, "CocatRsSettings",
                            lambda: SimpleNamespace(server_url="https://h/", username="u", password="p"))
        monkeypatch.setattr(plugin_module, "SciQLopPluginsSettings",
                            lambda: _plugins(collaborative_catalogs=builtin_enabled))
        monkeypatch.setattr(plugin_module, "user_data_dir", lambda name: tmp_path / name)
        plugin = plugin_module.load(None)
        made.append(plugin)
        return plugin

    made = []
    yield load
    for plugin in made:
        CatalogRegistry.instance()._forget_for_tests(plugin.provider)


def test_load_registers_provider_by_name(loaded):
    plugin = loaded(False)
    assert CatalogRegistry.instance().provider_by_name("Shared (cocat-rs)") is plugin.provider
    assert plugin.provider._author == "u"
    assert plugin.provider._session.url == "https://h"


@pytest.fixture
def warnings(monkeypatch):
    seen = []
    monkeypatch.setattr(plugin_module, "log", SimpleNamespace(warning=lambda msg, *a: seen.append(msg % a)))
    return seen


def test_warns_when_builtin_enabled(loaded, warnings):
    loaded(True)
    assert len(warnings) == 1 and "Collaborative Catalogs" in warnings[0]


def test_no_warning_when_builtin_disabled(loaded, warnings):
    loaded(False)
    assert warnings == []


def test_close_leaves_joined_rooms(loaded, room):
    plugin = loaded(False)
    plugin.provider.attach_room("r", room)
    asyncio.run(plugin.close())
    assert plugin.provider.catalogs() == [] and plugin.provider._rooms == {}


def test_credentials_typed_after_load_are_used(loaded, monkeypatch):
    plugin = loaded(False)
    monkeypatch.setattr(plugin_module, "CocatRsSettings",
                        lambda: SimpleNamespace(server_url="https://h/", username="new", password="pw"))
    assert plugin.provider._session._credentials() == ("new", "pw")
