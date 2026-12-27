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
    monkeypatch.setattr(cli_update, "_chosen_channel", lambda: "latest")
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
    monkeypatch.setattr(cli_update, "_chosen_channel", lambda: "stable")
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
    assert cli_update._chosen_channel() == channel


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


@pytest.fixture
def homebrew(cli, tmp_path, monkeypatch):
    """`cli` as Homebrew installs it: a link to a copy in the Caskroom, which `claude update` leaves alone."""
    def install(cask):
        prefix = tmp_path / "homebrew"
        kept = prefix / "Caskroom" / cask / "2.1.332" / "claude"
        kept.parent.mkdir(parents=True)
        kept.write_text(f"#!{sys.executable}\nimport pathlib, sys\n"
                        f"version = pathlib.Path({str(tmp_path / 'version')!r}).read_text()\n"
                        "print(version if sys.argv[1] == '--version' else 'brew upgrade ' + 'claude-code')\n")
        (prefix / "bin").mkdir()
        brew, link = prefix / "bin" / "brew", prefix / "bin" / "claude"
        brew.write_text(f"#!{sys.executable}\nimport pathlib, sys\n"
                        f"folder = pathlib.Path({str(tmp_path)!r})\n"
                        "(folder / 'brewed').write_text(' '.join(sys.argv[1:]))\n"
                        "if not (folder / 'behind').exists():\n    (folder / 'version').write_text('2.1.358')\n"
                        "else:\n    print('Warning: Not upgrading, the latest version is already installed')\n")
        for program in (kept, brew):
            program.chmod(0o755)
        link.symlink_to(kept)
        monkeypatch.setattr(backend_module, "resolve_claude_executable", lambda: str(link))
        return link
    return install


@pytest.mark.parametrize("cask", ["claude-code", "claude-code@latest"])
def test_homebrew_updates_the_claude_code_it_installed(cask, homebrew, tmp_path):
    homebrew(cask)
    asyncio.run(_backend().install_update())
    assert (tmp_path / "brewed").read_text() == f"upgrade --cask {cask}"
    assert (tmp_path / "version").read_text() == "2.1.358"


@pytest.mark.parametrize("cask, offered", [("claude-code", "2.1.352"), ("claude-code@latest", "2.1.358")])
def test_the_homebrew_package_decides_the_channel(cask, offered, homebrew):
    assert cli_update.available(str(homebrew(cask))).latest == offered


def test_a_homebrew_update_that_changes_nothing_says_why(homebrew, tmp_path):
    homebrew("claude-code@latest")
    (tmp_path / "behind").touch()
    with pytest.raises(RuntimeError, match="still 2.1.332.*already installed"):
        asyncio.run(_backend().install_update())
