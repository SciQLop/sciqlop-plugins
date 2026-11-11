"""GeminiBackend is a thin AcpAgentBackend shell running `gemini --acp`, found even when
SciQLop was started from the macOS Dock with a minimal PATH."""
import pytest


def _executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env node\n")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def nowhere(monkeypatch, tmp_path):
    """No gemini or node on PATH, and no install folder holding one."""
    from sciqlop_gemini import backend as bk
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    monkeypatch.setattr(bk.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(bk, "SYSTEM_BINS", (tmp_path / "opt" / "homebrew" / "bin",))
    return tmp_path


def test_backend_is_acp_shell_running_gemini_acp(monkeypatch, tmp_path):
    acp_core = pytest.importorskip("SciQLop.components.agents.acp")
    from sciqlop_gemini import backend as bk

    gemini = _executable(tmp_path / "bin" / "gemini")
    node = _executable(tmp_path / "bin" / "node")
    monkeypatch.setattr(bk.shutil, "which", lambda name: gemini if name == "gemini" else None)
    assert issubclass(bk.GeminiBackend, acp_core.AcpAgentBackend)
    assert bk.GeminiBackend.display_name == "Gemini"
    assert bk.GeminiBackend.cli_label == "Gemini CLI"
    assert bk.GeminiBackend.supports_sessions is False  # Gemini can resume a chat but not list them
    assert bk.GeminiBackend.model_choices == [("Default (Gemini CLI)", None)]
    assert bk.GeminiBackend.__new__(bk.GeminiBackend).acp_command() == [node, gemini, "--acp"]


def test_found_in_homebrew_when_the_dock_gave_a_minimal_path(nowhere):
    from sciqlop_gemini import backend as bk

    gemini = _executable(nowhere / "opt" / "homebrew" / "bin" / "gemini")
    node = _executable(nowhere / "opt" / "homebrew" / "bin" / "node")
    assert bk.gemini_command() == [node, gemini, "--acp"]


def test_found_in_the_user_npm_prefix(nowhere):
    from sciqlop_gemini import backend as bk

    gemini = _executable(nowhere / "home" / ".npm-global" / "bin" / "gemini")
    assert bk.gemini_command() == [gemini, "--acp"]  # no node beside it nor on PATH: let its shebang try


def test_node_from_path_when_not_beside_gemini(nowhere, monkeypatch):
    from sciqlop_gemini import backend as bk

    gemini = _executable(nowhere / "home" / ".local" / "bin" / "gemini")
    monkeypatch.setattr(bk.shutil, "which", lambda name: "/usr/bin/node" if name == "node" else None)
    assert bk.gemini_command() == ["/usr/bin/node", gemini, "--acp"]


def test_a_windows_npm_shim_runs_its_script_with_node(tmp_path):
    """npm's gemini.cmd cannot be spawned without a shell: run the bundle it points at."""
    from sciqlop_gemini import backend as bk

    shim = tmp_path / "npm" / "gemini.cmd"
    assert bk._script(shim) == tmp_path / "npm" / "node_modules" / "@google" / "gemini-cli" / "bundle" / "gemini.js"
    assert bk._script(tmp_path / "bin" / "gemini") == tmp_path / "bin" / "gemini"


def test_constructs_without_cli_and_says_how_to_install_when_started(nowhere):
    from SciQLop.components.agents.backend import BackendContext
    from sciqlop_gemini import backend as bk

    ctx = BackendContext(main_window=None, tools=[], tempdir=nowhere, confirm_cb=lambda *a: True)
    backend = bk.GeminiBackend(ctx)  # must not raise: it would fail every later agent plugin
    with pytest.raises(RuntimeError, match="npm install -g @google/gemini-cli"):
        backend.acp_command()
