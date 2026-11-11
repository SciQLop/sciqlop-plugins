"""AntigravityBackend is a thin AcpAgentBackend shell running `agy acp`, found even when
SciQLop was started from the macOS Dock with a minimal PATH."""
import pytest


def _executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def nowhere(monkeypatch, tmp_path):
    """No agy on PATH nor in any install folder."""
    from sciqlop_antigravity import backend as bk
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    monkeypatch.setattr(bk.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(bk, "SYSTEM_BINS", (tmp_path / "opt" / "homebrew" / "bin",))
    return tmp_path


def test_backend_is_acp_shell_running_agy_acp(monkeypatch):
    acp_core = pytest.importorskip("SciQLop.components.agents.acp")
    from sciqlop_antigravity import backend as bk

    monkeypatch.setattr(bk.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert issubclass(bk.AntigravityBackend, acp_core.AcpAgentBackend)
    assert bk.AntigravityBackend.display_name == "Antigravity"
    assert bk.AntigravityBackend.cli_label == "Antigravity CLI"
    assert bk.AntigravityBackend.__new__(bk.AntigravityBackend).acp_command() == ["/usr/bin/agy", "acp"]


def test_found_where_its_installer_puts_it_when_the_dock_gave_a_minimal_path(nowhere):
    from sciqlop_antigravity import backend as bk

    agy = _executable(nowhere / "home" / ".local" / "bin" / "agy")
    assert bk.agy_command() == [agy, "acp"]


def test_found_in_a_system_folder(nowhere):
    from sciqlop_antigravity import backend as bk

    agy = _executable(nowhere / "opt" / "homebrew" / "bin" / "agy")
    assert bk.agy_command() == [agy, "acp"]


def test_constructs_without_cli_and_says_how_to_install_when_started(nowhere):
    from SciQLop.components.agents.backend import BackendContext
    from sciqlop_antigravity import backend as bk

    ctx = BackendContext(main_window=None, tools=[], tempdir=nowhere, confirm_cb=lambda *a: True)
    backend = bk.AntigravityBackend(ctx)  # must not raise: it would fail every later agent plugin
    with pytest.raises(RuntimeError, match="antigravity.google/cli"):
        backend.acp_command()


def test_models_are_asked_of_agy_after_the_default(monkeypatch):
    from sciqlop_antigravity import backend as bk

    monkeypatch.setattr(bk.shutil, "which", lambda name: f"/usr/bin/{name}")
    asked = []
    monkeypatch.setattr(bk, "acp_config_options", lambda command: asked.append(command) or {
        "model": [("Gemini 4 Argon", "gemini-4-argon")]})
    assert bk.fetch_models() == [("Default (Antigravity)", None), ("Gemini 4 Argon", "gemini-4-argon")]
    assert asked == [["/usr/bin/agy", "acp"]]


def test_no_agy_no_probe(nowhere, monkeypatch):
    from sciqlop_antigravity import backend as bk

    monkeypatch.setattr(bk, "acp_config_options", lambda command: pytest.fail("nothing to probe"))
    assert bk.fetch_models() == [("Default (Antigravity)", None)]
