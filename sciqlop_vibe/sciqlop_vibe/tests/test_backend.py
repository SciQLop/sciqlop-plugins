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
    assert backend.acp_command() == ["vibe-acp"]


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
    assert asked == [["vibe-acp"]]


def test_fetch_models_without_cli_or_answer_returns_default_only(monkeypatch):
    from sciqlop_vibe import backend as bk

    monkeypatch.setattr(bk, "acp_config_options", lambda command: {})
    monkeypatch.setattr(bk.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert bk.fetch_models() == [("Default (Mistral Vibe)", None)]
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    monkeypatch.setattr(bk, "acp_config_options", lambda command: pytest.fail("no CLI: nothing to probe"))
    assert bk.fetch_models() == [("Default (Mistral Vibe)", None)]
