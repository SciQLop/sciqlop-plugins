"""What the chat learns from an answer that fails, or is only starting."""
import asyncio

import pytest

from claude_agent_sdk import ResultMessage
from claude_agent_sdk.types import SystemMessage
from sciqlop_claude.backend import ClaudeBackend, _SDK_AVAILABLE

from test_background_task_desync import _assistant, _ctx, _result, _SharedStreamClient

pytestmark = pytest.mark.skipif(not _SDK_AVAILABLE, reason="claude-agent-sdk not importable")


def _failure(subtype, **details):
    return ResultMessage(subtype=subtype, duration_ms=0, duration_api_ms=0,
                         is_error=True, num_turns=1, session_id="s", **details)


def _answer(backend, *messages):
    backend._client = _SharedStreamClient(messages)
    seen = []

    async def turn():
        async for block in backend.ask("question"):
            seen.append(block.text)

    return seen, turn


def test_an_api_error_fails_the_answer_after_showing_it(tmp_path):
    """The chat sends the next waiting message after an answer that ended well: it must not after this one."""
    seen, turn = _answer(ClaudeBackend(_ctx(tmp_path)), _assistant("You've hit your limit"),
                         _failure("success", api_error_status=429))
    with pytest.raises(RuntimeError, match="429"):
        asyncio.run(turn())
    assert seen == ["You've hit your limit"]


def test_an_error_says_what_claude_reported(tmp_path):
    _, turn = _answer(ClaudeBackend(_ctx(tmp_path)), _failure("error_during_execution", errors=["out of memory"]))
    with pytest.raises(RuntimeError, match="out of memory"):
        asyncio.run(turn())


def test_a_stopped_answer_is_no_failure(tmp_path):
    backend = ClaudeBackend(_ctx(tmp_path))

    class _Interrupted(_SharedStreamClient):
        async def interrupt(self):
            pass

        def receive_messages(self):
            async def stream():
                await backend.cancel()
                yield _failure("error_during_execution")
            return stream()

    backend._client = _Interrupted([])

    async def turn():
        return [block async for block in backend.ask("question")]

    assert asyncio.run(turn()) == []


def test_the_answer_after_a_stopped_one_can_fail(tmp_path):
    backend = ClaudeBackend(_ctx(tmp_path))
    asyncio.run(backend.cancel())
    _, turn = _answer(backend, _failure("success", api_error_status=500))
    with pytest.raises(RuntimeError):
        asyncio.run(turn())


def test_the_conversation_has_a_name_as_soon_as_the_first_answer_starts(tmp_path):
    """Stopped before its end, the answer can then go on in the same conversation."""
    backend = ClaudeBackend(_ctx(tmp_path))
    names = []
    backend._client = _SharedStreamClient([
        SystemMessage(subtype="init", data={"session_id": "new"}), _assistant("hello"), _result()])

    async def turn():
        async for _ in backend.ask("question"):
            names.append(backend.current_session_id())

    asyncio.run(turn())
    assert names == ["new"]
