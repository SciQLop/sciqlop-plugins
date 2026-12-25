"""How a tool is asked for and shown."""
import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from sciqlop_copilot import backend


@dataclass
class _Step:
    tool_name: str = ""
    tool_input: dict = field(default_factory=dict)
    result: object = None
    tool_use_id: str = ""


def _agent(tmp_path, confirm_cb, mode="confirm"):
    ran = []
    tool = {"name": "sciqlop_exec_python", "description": "", "input_schema": {}, "gated": True,
            "handler": lambda args: ran.append(args) or "4"}
    return backend.CopilotBackend(SimpleNamespace(
        main_window=None, tools=[tool], confirm_cb=confirm_cb, write_mode=mode, guidance="", tempdir=tmp_path)), ran


def _run(agent):
    return asyncio.run(agent._execute_tool("sciqlop_exec_python", {"code": "2+2"}))[0]


@pytest.mark.parametrize("answer", [True, False])
def test_the_question_says_that_the_tool_is_sciqlops(tmp_path, answer):
    """Only then does SciQLop offer to allow it for the whole conversation."""
    asked = []

    async def confirm(name, args, *, sciqlop_tool=False):
        asked.append((name, args, sciqlop_tool))
        return answer

    agent, ran = _agent(tmp_path, confirm)
    _run(agent)
    assert asked == [("sciqlop_exec_python", {"code": "2+2"}, True)] and bool(ran) is answer


def test_an_older_sciqlop_is_asked_its_way(tmp_path):
    async def confirm(name, args):
        return True

    agent, ran = _agent(tmp_path, confirm)
    assert _run(agent) == "4" and ran


@pytest.mark.parametrize("mode", ["confirm", "a mode nobody knows"])
def test_without_a_way_to_ask_nothing_runs(tmp_path, mode):
    agent, ran = _agent(tmp_path, None, mode)
    _run(agent)
    assert ran == []


def test_the_conversation_shows_what_was_done(tmp_path, monkeypatch):
    async def fake_stream(url, headers, body, text_parts, tool_calls):
        if body["messages"][-1]["role"] == "user":
            tool_calls.append({"id": "c1", "function": {"name": "sciqlop_exec_python", "arguments": '{"code": "2+2"}'}})
        else:
            text_parts.append("done")
        return
        yield

    monkeypatch.setattr(backend, "_stream_sse", fake_stream)
    monkeypatch.setattr(backend, "ToolActivityBlock", _Step)
    agent, _ran = _agent(tmp_path, None, "yolo")
    agent._token_cache = SimpleNamespace(get=lambda: SimpleNamespace(token="t", api_base="http://unused"))
    monkeypatch.setattr(agent, "_refresh_token_cache", lambda: agent._token_cache)
    agent._model = "m"

    async def ask():
        return [block async for block in agent.ask("2+2?")]

    steps = [b for b in asyncio.run(ask()) if isinstance(b, _Step)]
    assert [(s.tool_name, s.tool_input, s.result, s.tool_use_id) for s in steps] == [
        ("sciqlop_exec_python", {"code": "2+2"}, None, "c1"), ("", {}, "4", "c1")]
