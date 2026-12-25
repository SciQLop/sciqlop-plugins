"""What Claude did, as SciQLop's chat wants to hear it: the same live and in a conversation read back.

The chat of SciQLop 0.15 shows more (failures, plans, whole results). An older one gets a short line, as before."""
from __future__ import annotations

import re
from typing import Any, Optional

from SciQLop.components.agents.chat import ToolActivityBlock

try:
    from SciQLop.components.agents.chat import PlanBlock, PlanEntry, SlashCommand
    NEW_CHAT = True
except ImportError:
    NEW_CHAT = False

_LONGEST_RESULT = 20_000  # the chat shows less; what it keeps is in memory for each step
_HOOK_RE = re.compile(r"^PreToolUse:\S+ hook error: ")  # before the words of our own refusal
_STATUSES = ("pending", "in_progress", "completed")


def _plan(tool_input: Any) -> Optional["PlanBlock"]:
    todos = tool_input.get("todos") if isinstance(tool_input, dict) else None
    if not isinstance(todos, list) or not all(isinstance(todo, dict) for todo in todos):
        return None
    return PlanBlock([PlanEntry(str(todo.get("content", "")),
                                todo["status"] if todo.get("status") in _STATUSES else "pending") for todo in todos])


def tool_use(name: str, tool_input: Any, use_id: str, step=ToolActivityBlock):
    plan = _plan(tool_input) if NEW_CHAT and name == "TodoWrite" else None
    if plan is not None:
        return plan
    return step(tool_name=name if NEW_CHAT else name.split("__")[-1], tool_input=tool_input or {}, tool_use_id=use_id)


def _text_of(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return "[image]" if item.get("type") == "image" else str(item.get("text", ""))
    return str(getattr(item, "text", None) or "")


def result_text(content: Any) -> str:
    return "\n".join(filter(None, map(_text_of, content))) if isinstance(content, list) else _text_of(content)


def told(text: str, is_error: bool) -> dict:
    """The fields of a step that its result fills."""
    text = _HOOK_RE.sub("", text)
    if NEW_CHAT:
        return {"result": text[:_LONGEST_RESULT], "failed": bool(is_error)}
    line = " ".join(text.split())
    return {"result": (f"error: {line}" if is_error and line else line)[:200]}


def add_blocks(blocks: list, more: list) -> None:
    """A plan is told whole each time: the last one replaces the one before."""
    for block in more:
        known = next((i for i, b in enumerate(blocks) if type(b) is type(block)), None) \
            if NEW_CHAT and isinstance(block, PlanBlock) else None
        if known is None:
            blocks.append(block)
        else:
            blocks[known] = block


def command(name: str, description: str = "") -> str:
    return SlashCommand(name, description) if NEW_CHAT else name
