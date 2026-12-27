"""Claude Code updates offered by the chat: which version is there, which is out, and installing it."""
import asyncio
import sys
import textwrap

import pytest

from sciqlop_claude import backend as backend_module
from sciqlop_claude import cli_update


@pytest.fixture
def cli(tmp_path):
    """A `claude` that keeps its version in a file; `update` and `install` put the newest one there."""
    (tmp_path / "version").write_text("2.1.332")
    script = tmp_path / "claude"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import pathlib, sys
        version = pathlib.Path({str(tmp_path / "version")!r})
        if sys.argv[1] == "--version":
            print(version.read_text(), "(Claude Code)")
        elif (version.parent / "broken").exists():
            print("Checking for updates"); print("No write permission"); sys.exit(1)
        else:
            (version.parent / "asked").write_text(sys.argv[1])
            if not (version.parent / "behind").exists():
                version.write_text("2.1.358")
        """))
    script.chmod(0o755)
    return script


@pytest.fixture(autouse=True)
def published(monkeypatch, cli):
    monkeypatch.setattr(cli_update, "_published", lambda: {"stable": "2.1.352", "latest": "2.1.358"})
    monkeypatch.setattr(cli_update, "_channel", lambda: "latest")
    monkeypatch.setattr(backend_module, "resolve_claude_executable", lambda: str(cli))
    monkeypatch.setattr(backend_module, "_bundled_cli", lambda: None)
    monkeypatch.setattr(backend_module, "fetch_models", lambda: [("Default", None), ("New", "new")])
    monkeypatch.setattr(backend_module.ClaudeBackend, "model_choices", [("Default", None)])
    monkeypatch.setattr(backend_module.ClaudeBackend, "_updates", 0)


def test_a_newer_version_is_offered(cli):
    assert cli_update.available(str(cli)) == ("Claude Code", "2.1.332", "2.1.358")


def test_versions_are_compared_as_numbers(cli, tmp_path):
    (tmp_path / "version").write_text("2.1.1000")
    assert cli_update.available(str(cli)) is None


def test_the_users_channel_is_followed(cli, tmp_path, monkeypatch):
    monkeypatch.setattr(cli_update, "_channel", lambda: "stable")
    assert cli_update.available(str(cli)).latest == "2.1.352"


def test_offline_nothing_is_offered(cli, monkeypatch):
    def offline():
        raise OSError("no network")

    monkeypatch.setattr(cli_update, "_published", offline)
    assert cli_update.available(str(cli)) is None


@pytest.mark.parametrize("settings, channel", [
    ('{"autoUpdatesChannel": "stable"}', "stable"), ("{}", "latest"), ("[]", "latest"), ("not json", "latest"),
    ('{"autoUpdatesChannel": "odd"}', "latest"), (None, "latest")])
def test_the_channel_comes_from_the_users_claude_settings(settings, channel, tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    if settings is not None:
        (tmp_path / "settings.json").write_text(settings)
    assert cli_update._channel() == channel


def _backend():
    backend = backend_module.ClaudeBackend.__new__(backend_module.ClaudeBackend)
    backend._lock = asyncio.Lock()
    return backend


def test_updating_runs_the_programs_own_update_and_lists_the_new_models(cli, tmp_path):
    asyncio.run(_backend().install_update())
    assert (tmp_path / "asked").read_text() == "update"
    assert (tmp_path / "version").read_text() == "2.1.358"
    assert ("New", "new") in backend_module.ClaudeBackend.model_choices


def test_the_copy_inside_the_sdk_is_left_alone_and_claude_code_is_installed(cli, tmp_path, monkeypatch):
    monkeypatch.setattr(backend_module, "_bundled_cli", lambda: str(cli))
    asyncio.run(_backend().install_update())
    assert (tmp_path / "asked").read_text() == "install"


def test_a_failed_update_says_what_the_program_said(cli, tmp_path):
    (tmp_path / "broken").touch()
    with pytest.raises(RuntimeError, match="No write permission"):
        asyncio.run(_backend().install_update())


def test_an_update_that_changes_nothing_is_not_called_done(cli, tmp_path):
    (tmp_path / "behind").touch()
    with pytest.raises(RuntimeError, match="still 2.1.332"):
        asyncio.run(_backend().install_update())


def test_every_open_chat_moves_to_the_new_version_at_its_next_message(cli, monkeypatch):
    async def steps():
        updating, other = _backend(), _backend()
        dropped = []

        async def disconnect():
            dropped.append(other)

        other._disconnect = disconnect
        await other._start_anew_if_needed()
        assert dropped == []
        await updating.install_update()
        await other._start_anew_if_needed()
        await other._start_anew_if_needed()
        assert dropped == [other]

    asyncio.run(steps())
