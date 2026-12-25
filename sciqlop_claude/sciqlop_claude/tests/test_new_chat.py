"""What the chat of SciQLop 0.15 shows more of: failures, plans, whole names, commands with their description, and
what a subscription covers. Older SciQLops get what they always got."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from SciQLop.components.agents import chat

pytestmark = pytest.mark.skipif(isinstance(chat, MagicMock) or not hasattr(chat, "SlashCommand"),
                                reason="needs the chat of SciQLop 0.15")

_SESSION = [
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t0", "name": "TodoWrite", "input": {"todos": [{"content": "look"}]}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t0", "content": "ok"}]}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "mcp__sciqlop__sciqlop_exec_python", "input": {"code": "1/0"}},
        {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "ls"}},
        {"type": "tool_use", "id": "t3", "name": "TodoWrite", "input": {"todos": [
            {"content": "look", "status": "completed", "activeForm": "Looking"},
            {"content": "probe", "status": "in_progress"}]}}]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "line 1\nZeroDivisionError"},
        {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": "x" * 900}]},
        {"type": "tool_result", "tool_use_id": "t3", "content": "Todos have been modified"}]}},
]


def _live(tmp_path):
    from claude_agent_sdk import types as sdk
    from sciqlop_claude.backend import ClaudeBackend
    from SciQLop.components.agents.chat.messages import append_block
    backend = object.__new__(ClaudeBackend)
    backend._tempdir = tmp_path
    message = chat.ChatMessage(role="assistant")
    for record in _SESSION:
        content = record["message"]["content"]
        part = sdk.AssistantMessage(model="m", content=[
            sdk.ToolUseBlock(id=b["id"], name=b["name"], input=b["input"]) for b in content
        ]) if record["type"] == "assistant" else sdk.UserMessage(content=[
            sdk.ToolResultBlock(tool_use_id=b["tool_use_id"], content=b["content"], is_error=b.get("is_error"))
            for b in content])
        for block in backend._decode_message(part):
            append_block(message, block)
    return message.blocks


def _read_back(tmp_path, monkeypatch):
    from sciqlop_claude import sessions
    transcript = tmp_path / "s.jsonl"
    transcript.write_text("\n".join(map(json.dumps, _SESSION)))
    monkeypatch.setattr(sessions, "_transcript_path", lambda *_: transcript)
    [message] = sessions.load_session_messages("s", image_tempdir=tmp_path)
    return message.blocks


@pytest.mark.parametrize("live", [True, False])
def test_steps_and_plan_are_the_same_live_and_read_back(tmp_path, monkeypatch, live):
    plan, failed, done = _live(tmp_path) if live else _read_back(tmp_path, monkeypatch)
    assert (failed.tool_name, failed.failed) == ("mcp__sciqlop__sciqlop_exec_python", True)
    assert failed.result == "line 1\nZeroDivisionError"
    assert (done.tool_name, done.failed, len(done.result)) == ("Bash", False, 900)
    assert [(e.text, e.status) for e in plan.entries] == [("look", "completed"), ("probe", "in_progress")]


def test_a_refusal_of_read_only_reads_without_the_words_of_the_cli():
    from sciqlop_claude import backend, steps
    assert steps.told(f"PreToolUse:Bash hook error: {backend._READ_ONLY_REFUSAL}", True)["result"].startswith(
        "The chat is in Read-only")


def test_a_strange_plan_is_only_a_step():
    from sciqlop_claude.steps import tool_use
    step = tool_use("TodoWrite", {"todos": "nope"}, "t", chat.ToolActivityBlock)
    assert isinstance(step, chat.ToolActivityBlock) and step.tool_name == "TodoWrite"


def test_an_older_sciqlop_gets_what_it_knows(monkeypatch):
    from sciqlop_claude import steps
    monkeypatch.setattr(steps, "NEW_CHAT", False)
    assert steps.tool_use("mcp__sciqlop__sciqlop_x", {}, "t", chat.ToolActivityBlock).tool_name == "sciqlop_x"
    assert isinstance(steps.tool_use("TodoWrite", {"todos": []}, "t", chat.ToolActivityBlock), chat.ToolActivityBlock)
    assert steps.told("a\nb " + "x" * 300, True) == {"result": ("error: a b " + "x" * 300)[:200]}
    assert steps.command("/x", "does x") == "/x"


@pytest.mark.parametrize("status, estimated", [
    ({"loggedIn": True, "authMethod": "claude.ai"}, True), ({"loggedIn": True, "authMethod": "api_key"}, False), (None, False)])
def test_a_subscription_is_not_billed(monkeypatch, status, estimated):
    from sciqlop_claude import backend as mod
    checks = []
    monkeypatch.setattr(mod, "resolve_claude_executable", lambda: "claude")
    monkeypatch.setattr(mod, "auth_status", lambda cli: checks.append(cli) or status)
    backend = object.__new__(mod.ClaudeBackend)
    backend._client, backend._rate_limits = None, {}
    backend._last_result = SimpleNamespace(usage={}, total_cost_usd=0.4, num_turns=1, duration_api_ms=1, session_id="s",
                                           model_usage=None)
    for _ in range(2):
        assert asyncio.run(backend.usage_snapshot()).cost.estimated is estimated
    assert len(checks) == 1, "it starts a program: once is enough"


def test_a_sciqlop_tool_is_named_as_one(tmp_path):
    from sciqlop_claude.backend import ClaudeBackend
    asked = []

    async def confirm(name, args, *, sciqlop_tool=False):
        asked.append((name, sciqlop_tool))
        return True

    tool = {"name": "sciqlop_exec_python", "gated": True, "description": "", "input_schema": {}, "handler": None}
    backend = ClaudeBackend(SimpleNamespace(main_window=None, tools=[tool], tempdir=str(tmp_path), confirm_cb=confirm,
                                            write_mode="confirm", ask_question_cb=None))
    for name in ("mcp__sciqlop__sciqlop_exec_python", "Bash", "mcp__other__sciqlop_exec_python"):
        asyncio.run(backend._permission_check(name, {}, None))
    assert asked == [("sciqlop_exec_python", True), ("Bash", False), ("mcp__other__sciqlop_exec_python", False)]


def test_commands_say_what_they_do():
    from sciqlop_claude.backend import ClaudeBackend

    async def info():
        return {"commands": [{"name": "compact", "description": "Free context"}, "clear"]}

    async def client():
        return SimpleNamespace(get_server_info=info)

    backend = object.__new__(ClaudeBackend)
    backend._slash_cache, backend._lock, backend._ensure_client = None, asyncio.Lock(), client
    commands = asyncio.run(backend.list_slash_commands())
    assert commands == ["/compact", "/clear"] and [c.description for c in commands] == ["Free context", ""]
