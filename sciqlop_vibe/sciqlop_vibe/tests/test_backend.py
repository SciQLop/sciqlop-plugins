"""VibeBackend is a thin AcpAgentBackend shell: right command, right labels,
and the model list read from Vibe itself over ACP."""
import pytest


def test_backend_is_acp_shell_with_vibe_acp_command(monkeypatch):
    acp_core = pytest.importorskip("SciQLop.components.agents.acp")
    from sciqlop_vibe import backend as bk
    from sciqlop_vibe.backend import VibeBackend

    monkeypatch.setattr(bk.shutil, "which", lambda name: f"/usr/bin/{name}")

    assert issubclass(VibeBackend, acp_core.AcpAgentBackend)
    assert VibeBackend.display_name == "Mistral Vibe"
    assert VibeBackend.supports_sessions is True
    assert VibeBackend.cli_label == "Mistral Vibe"
    backend = VibeBackend.__new__(VibeBackend)
    assert backend.acp_command() == ["/usr/bin/vibe-acp"]


def test_backend_constructs_without_cli_and_says_so_when_started(monkeypatch, tmp_path):
    """Raising in __init__ would fail the load of this and every later agent plugin."""
    from SciQLop.components.agents.backend import BackendContext
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    ctx = BackendContext(main_window=None, tools=[], tempdir=tmp_path, confirm_cb=lambda *a: True)
    backend = bk.VibeBackend(ctx)  # must not raise
    with pytest.raises(RuntimeError, match="uv tool install --python 3.13 mistral-vibe"):
        backend.acp_command()


def test_fetch_models_lists_what_vibe_offers_after_the_default(monkeypatch):
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk.shutil, "which", lambda name: f"/usr/bin/{name}")
    asked = []
    monkeypatch.setattr(bk, "acp_config_options", lambda command: asked.append(command) or {
        "model": [("Devstral 2", "devstral-2"), ("Mistral Medium", "mistral-medium")],
        "mode": [("Plan", "plan")]})
    assert bk.fetch_models() == [("Default (Mistral Vibe)", None), ("Devstral 2", "devstral-2"),
                                 ("Mistral Medium", "mistral-medium")]
    assert asked == [["/usr/bin/vibe-acp"]]


def test_fetch_models_without_cli_or_answer_returns_default_only(monkeypatch):
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk, "acp_config_options", lambda command: {})
    monkeypatch.setattr(bk.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert bk.fetch_models() == [("Default (Mistral Vibe)", None)]
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    monkeypatch.setattr(bk, "acp_config_options", lambda command: pytest.fail("no CLI: nothing to probe"))
    assert bk.fetch_models() == [("Default (Mistral Vibe)", None)]


def _installed_by_uv(folder):
    folder.mkdir(parents=True)
    exe = folder / "vibe-acp"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    return str(exe)


def test_finds_vibe_in_uv_tool_bin_when_path_lacks_it(monkeypatch, tmp_path):
    """An app started from the macOS Dock does not get the shell's PATH, so ~/.local/bin
    (where `uv tool install` puts commands) is invisible to shutil.which."""
    from sciqlop_vibe import backend as bk

    for var in ("UV_TOOL_BIN_DIR", "XDG_BIN_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    monkeypatch.setattr(bk.Path, "home", classmethod(lambda cls: tmp_path))
    exe = _installed_by_uv(tmp_path / ".local" / "bin")
    assert bk.VibeBackend.__new__(bk.VibeBackend).acp_command() == [exe]
    monkeypatch.setattr(bk, "acp_config_options", lambda command: {"model": [("M", "m")]} if command == [exe] else {})
    assert ("M", "m") in bk.fetch_models()


def test_honours_uv_tool_bin_dir(monkeypatch, tmp_path):
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    monkeypatch.setattr(bk.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path / "tools"))
    exe = _installed_by_uv(tmp_path / "tools")
    assert bk.vibe_acp() == exe


class _Missing(Exception):
    pass


def test_with_workspace_tools_vibe_runs_from_the_workspace(monkeypatch):
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk.shutil, "which", lambda name: "/usr/bin/vibe-acp")
    monkeypatch.setattr(bk, "tool_command", lambda name: f"/ws/.tools/bin/{name}")
    assert bk.vibe_acp() == "/ws/.tools/bin/vibe-acp"  # the workspace's copy, never PATH


def test_a_missing_workspace_tool_reaches_the_dock_so_it_offers_the_install(monkeypatch, tmp_path):
    from SciQLop.components.agents.backend import BackendContext
    from sciqlop_vibe import backend as bk

    def missing(name):
        raise _Missing(name)
    monkeypatch.setattr(bk, "tool_command", missing)
    ctx = BackendContext(main_window=None, tools=[], tempdir=tmp_path, confirm_cb=lambda *a: True)
    with pytest.raises(_Missing):
        bk.VibeBackend(ctx)
    assert bk.fetch_models() == [("Default (Mistral Vibe)", None)]


def test_an_undeclared_tool_falls_back_to_path(monkeypatch):
    """LookupError: no active plugin declares vibe-acp (e.g. a folder plugin not marked active)."""
    from sciqlop_vibe import backend as bk

    def undeclared(name):
        raise LookupError(name)
    monkeypatch.setattr(bk, "tool_command", undeclared)
    monkeypatch.setattr(bk.shutil, "which", lambda name: "/usr/bin/vibe-acp")
    assert bk.vibe_acp() == "/usr/bin/vibe-acp"


def test_models_are_read_again_once_vibe_is_there(monkeypatch, tmp_path):
    """After the dock's one-click install the backend is created again: the list read at load
    (only "Default", Vibe was missing) must not stay until the next start."""
    from SciQLop.components.agents.backend import BackendContext
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk, "tool_command", lambda name: f"/ws/.tools/bin/{name}")
    monkeypatch.setattr(bk, "acp_config_options", lambda command: {"model": [("Medium", "mistral-medium-3.5")]})
    monkeypatch.setattr(bk.VibeBackend, "model_choices", [("Default (Mistral Vibe)", None)])
    bk.VibeBackend(BackendContext(main_window=None, tools=[], tempdir=tmp_path, confirm_cb=lambda *a: True))
    assert ("Medium", "mistral-medium-3.5") in bk.VibeBackend.model_choices


def test_a_vibe_that_names_no_model_is_asked_once(monkeypatch, tmp_path):
    """Signed out, it names none. Asking takes seconds, and every conversation has a backend of its own."""
    from SciQLop.components.agents.backend import BackendContext
    from sciqlop_vibe import backend as bk

    asked = []
    monkeypatch.setattr(bk, "tool_command", lambda name: f"/ws/.tools/bin/{name}")
    monkeypatch.setattr(bk, "acp_config_options", lambda command: asked.append(command) or {})
    bk.VibeBackend.model_choices = bk.fetch_models()  # as load() does
    for _ in range(3):
        bk.VibeBackend(BackendContext(main_window=None, tools=[], tempdir=tmp_path, confirm_cb=lambda *a: True))
    assert len(asked) == 1


@pytest.fixture(autouse=True)
def _no_workspace_tools_unless_a_test_says_so(monkeypatch, tmp_path):
    """Also hides uv's tool folders: a Vibe really installed in ~/.local/bin would be found."""
    from sciqlop_vibe import backend as bk
    monkeypatch.setattr(bk, "tool_command", None)
    for var in ("UV_TOOL_BIN_DIR", "XDG_BIN_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(bk.Path, "home", classmethod(lambda cls: tmp_path / "empty-home"))
    monkeypatch.setattr(bk.VibeBackend, "model_choices", list(bk._DEFAULT_MODEL_CHOICES))
    monkeypatch.setattr(bk, "_asked_for_models", set(), raising=False)
