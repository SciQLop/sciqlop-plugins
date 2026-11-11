"""Plugin manifest sanity checks."""
import json
from pathlib import Path


_PLUGIN_DIR = Path(__file__).resolve().parent.parent


def test_plugin_json_parses_and_has_required_fields():
    data = json.loads((_PLUGIN_DIR / "plugin.json").read_text())
    assert data["name"]
    assert data["version"]
    assert any("agent-client-protocol" in dep for dep in data["python_dependencies"])
    assert data["disabled"] is False


def test_pyproject_declares_entry_point():
    pyproject = (_PLUGIN_DIR.parent / "pyproject.toml").read_text()
    assert 'sciqlop_vibe = "sciqlop_vibe"' in pyproject
    assert "agent-client-protocol" in pyproject


def test_plugin_json_declares_vibe_as_a_workspace_tool():
    data = json.loads((_PLUGIN_DIR / "plugin.json").read_text())
    [tool] = data["tools"]
    assert tool["package"] == "mistral-vibe" and "vibe-acp" in tool["commands"]
