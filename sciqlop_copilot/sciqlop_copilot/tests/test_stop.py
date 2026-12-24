"""Stop, and what an interrupted answer leaves in the history sent with the next question."""
import asyncio
from types import SimpleNamespace

import pytest

from sciqlop_copilot import backend


@pytest.fixture
def agent(monkeypatch, tmp_path):
    """Calls `slow_tool` once, then answers "done"."""
    started = asyncio.Event()

    async def slow_tool(_args):
        started.set()
        await asyncio.sleep(30)

    async def fake_stream(url, headers, body, text_parts, tool_calls):
        if any(m["role"] == "user" and m["content"] == "use the tool" for m in body["messages"][-1:]):
            tool_calls.append({"id": "c1", "function": {"name": "slow_tool", "arguments": "{}"}})
        else:
            text_parts.append("done")
        return
        yield

    monkeypatch.setattr(backend, "_stream_sse", fake_stream)
    token = SimpleNamespace(get=lambda: SimpleNamespace(token="t", api_base="http://unused"))
    tool = {"name": "slow_tool", "description": "", "input_schema": {}, "handler": slow_tool}
    built = backend.CopilotBackend(SimpleNamespace(
        main_window=None, tools=[tool], confirm_cb=None, write_mode="none", guidance="", tempdir=tmp_path))
    built._token_cache = token
    monkeypatch.setattr(built, "_refresh_token_cache", lambda: token)
    built.started = started
    return built


async def _ask(agent, prompt):
    return [block async for block in agent.ask(prompt)]


async def _stopped_in_a_tool(agent):
    await agent.set_model("some-model")
    answer = asyncio.ensure_future(_ask(agent, "use the tool"))
    await agent.started.wait()
    await agent.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(answer, 2)


def test_stop_ends_the_answer_at_once(agent):
    asyncio.run(_stopped_in_a_tool(agent))


def test_the_next_question_carries_no_call_without_a_result(agent):
    async def scenario():
        await _stopped_in_a_tool(agent)
        await _ask(agent, "hello")

    asyncio.run(scenario())
    assert [m["role"] for m in agent._history] == ["user", "assistant", "user", "assistant"]
    assert not any(m.get("tool_calls") for m in agent._history)


def test_stop_without_an_answer_does_nothing(agent):
    asyncio.run(agent.cancel())


def test_says_it_has_no_session_id(agent):
    """SciQLop up to 0.14.2 calls it after each answer, whether or not it exists."""
    assert agent.current_session_id() is None
