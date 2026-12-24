"""Claude's own tools (shell, file edits, ...) follow the chat's mode, like SciQLop's tools that change something.

`can_use_tool` is not enough alone: an allow rule or a default mode in the user's Claude settings answers before
it runs. Hence the explicit permission mode and the PreToolUse hook that holds Read-only.
"""
import asyncio
from types import SimpleNamespace

import pytest

from sciqlop_claude.backend import _SDK_AVAILABLE, ClaudeBackend

pytestmark = pytest.mark.skipif(not _SDK_AVAILABLE, reason="claude-agent-sdk not importable")

_TOOLS = [{"name": "sciqlop_list_panels", "gated": False, "description": "", "input_schema": {}, "handler": None},
          {"name": "sciqlop_exec_python", "gated": True, "description": "", "input_schema": {}, "handler": None}]
_CHANGING = ["Bash", "Write", "Edit", "mcp__other__sciqlop_list_panels", "ToolOfTomorrow"]
_READING = ["Read", "Grep", "Skill", "Agent", "mcp__sciqlop__sciqlop_list_panels"]


def _backend(tmp_path, mode, answer=False):
    asked = []

    async def confirm(name, tool_input):
        asked.append((name, tool_input))
        return answer

    return ClaudeBackend(SimpleNamespace(
        main_window=None, tools=_TOOLS, tempdir=str(tmp_path), confirm_cb=confirm, write_mode=mode,
        ask_question_cb=None)), asked


def _allowed(backend, tool, tool_input=None, context=None):
    result = asyncio.run(backend._permission_check(tool, tool_input or {}, context))
    return result.behavior == "allow"


@pytest.mark.parametrize("tool", _CHANGING)
def test_read_only_refuses_without_asking(tmp_path, tool):
    backend, asked = _backend(tmp_path, "none", answer=True)
    assert not _allowed(backend, tool)
    assert asked == []


@pytest.mark.parametrize("tool", _CHANGING)
@pytest.mark.parametrize("answer", [True, False])
def test_ask_mode_asks_and_follows_the_answer(tmp_path, tool, answer):
    backend, asked = _backend(tmp_path, "confirm", answer)
    assert _allowed(backend, tool, {"command": "ls"}) is answer
    assert asked == [(tool, {"command": "ls"})]


@pytest.mark.parametrize("tool", _CHANGING)
def test_auto_approve_does_not_ask(tmp_path, tool):
    backend, asked = _backend(tmp_path, "yolo")
    assert _allowed(backend, tool)
    assert asked == []


@pytest.mark.parametrize("tool", _READING)
@pytest.mark.parametrize("mode", ["none", "confirm", "yolo"])
def test_reading_is_never_asked_about(tmp_path, tool, mode):
    backend, asked = _backend(tmp_path, mode)
    assert _allowed(backend, tool)
    assert asked == []


def test_the_question_uses_the_name_claude_code_gives_the_tool(tmp_path):
    backend, asked = _backend(tmp_path, "confirm")
    _allowed(backend, "Bash", context=SimpleNamespace(display_name="Run command"))
    assert asked[0][0] == "Run command"


def _connected_options(monkeypatch, backend):
    from sciqlop_claude import backend as bk

    captured = {}

    class _FakeClient:
        def __init__(self, options):
            captured["options"] = options

        async def connect(self):
            return None

    monkeypatch.setattr(bk, "ClaudeSDKClient", _FakeClient)
    asyncio.run(backend._ensure_client())
    return captured["options"]


def _hook_decision(options, tool):
    (matcher,) = options.hooks["PreToolUse"]
    (hook,) = matcher.hooks
    out = asyncio.run(hook({"tool_name": tool, "tool_input": {}}, "id", {"signal": None}))
    return out.get("hookSpecificOutput", {}).get("permissionDecision")


def test_read_only_holds_against_the_users_own_allow_rules(tmp_path, monkeypatch):
    backend, _ = _backend(tmp_path, "none")
    options = _connected_options(monkeypatch, backend)
    assert [_hook_decision(options, t) for t in _CHANGING] == ["deny"] * len(_CHANGING)
    assert [_hook_decision(options, t) for t in [*_READING, "AskUserQuestion"]] == [None] * (len(_READING) + 1)


def test_the_hook_follows_a_mode_changed_while_connected(tmp_path, monkeypatch):
    backend, _ = _backend(tmp_path, "none")
    options = _connected_options(monkeypatch, backend)
    for mode, decision in [("confirm", None), ("yolo", None), ("none", "deny")]:
        backend.set_write_mode(mode)
        assert _hook_decision(options, "Bash") == decision


def test_a_default_mode_of_the_users_settings_does_not_apply(tmp_path, monkeypatch):
    backend, _ = _backend(tmp_path, "confirm")
    assert _connected_options(monkeypatch, backend).permission_mode == "default"
