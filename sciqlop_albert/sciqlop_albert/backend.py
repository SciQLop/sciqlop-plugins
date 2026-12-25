"""Albert backend — OpenAI-compatible chat completions with tool calling."""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import uuid
from pathlib import Path
from typing import AsyncIterator, Dict, List, Optional

import httpx

from SciQLop.components.agents import BackendContext, SessionEntry
from SciQLop.components.agents.backend import StreamBlock
from SciQLop.components.agents.chat import (
    ChatMessage,
    ImageBlock,
    TextBlock,
    ToolActivityBlock,
    write_b64_image,
)
from SciQLop.components.agents.settings import AgentWriteMode

from .settings import AlbertSettings

_DEFAULT_BASE_URL = "https://albert.api.etalab.gouv.fr/v1"

_WORKED_EXAMPLE = """\
WORKED EXAMPLE — "plot ACE magnetic field". Albert drives smaller models than \
the CLI backends, so the drill-down is spelled out step by step:

Step 1: sciqlop_products_tree(path="")
  -> returns providers: ["speasy", ...]
Step 2: sciqlop_products_tree(path="speasy")        -> ["amda", "cda", "ssc", ...]
Step 3: sciqlop_products_tree(path="speasy//amda")  -> ["Parameters", "Catalogs", ...]
Step 4: sciqlop_products_tree(path="speasy//amda//Parameters")  -> missions
Step 5: keep drilling until you reach a leaf with a full path
Step 6: sciqlop_create_panel()                      -> panel name, e.g. "Panel0"
Step 7: sciqlop_exec_python(code="plot_panel('Panel0').plot_product('speasy//amda//Parameters//ACE//MFI//mfi_final//imf', plot_type=PlotType.TimeSeries)")
Step 8: sciqlop_wait_for_plot_data(name="Panel0")
Step 9: sciqlop_screenshot_panel(name="Panel0")

Each "//" separates one tree level. Do NOT skip levels or guess paths.

TROUBLESHOOTING:
- If sciqlop_products_tree("") is empty the tree may still be loading — retry, \
or browse sciqlop_speasy_inventory("") and plot via speasy directly.
- If a tool errors, read the message and retry with corrected arguments. Do NOT \
give up after one failed attempt.
- NEVER say "I don't have access to tools" or "I can't help". You DO have tools.
- When the user asks about problems or errors, call sciqlop_window_state first.

"""

_WRITES_ENABLED = """\
Write functions — ENABLED (user will be prompted to approve each call):
  sciqlop_create_panel, sciqlop_set_time_range, sciqlop_exec_python, \
sciqlop_create_notebook, sciqlop_write_notebook_cell, \
sciqlop_insert_notebook_cell, sciqlop_delete_notebook_cell

"""

_WRITES_DISABLED = """\
Write functions are DISABLED. Do NOT call sciqlop_create_panel, \
sciqlop_set_time_range, sciqlop_exec_python, or notebook-editing tools — \
they will be rejected. Tell the user that the chat is in "Read-only" mode, \
and that the mode is chosen at the bottom of the chat.

"""



def _system_prompt(guidance: str, allow_writes: bool) -> str:
    """Workspace guidance, the Albert-specific worked example, then the
    write-mode block.

    `guidance` is the workspace `AGENTS.md` handed over by SciQLop core —
    its managed block plus whatever the user wrote for this workspace.
    Albert talks to an HTTP API and reads no files, so this is the only way
    those rules reach it.
    """
    return (guidance.strip() + "\n\n" + _WORKED_EXAMPLE
            + (_WRITES_ENABLED if allow_writes else _WRITES_DISABLED))


def _api_key() -> str:
    env = os.environ.get("ALBERT_API_KEY", "")
    if env:
        return env
    return AlbertSettings().api_key


def _base_url() -> str:
    env = os.environ.get("ALBERT_BASE_URL", "")
    if env:
        return env
    return AlbertSettings().base_url or _DEFAULT_BASE_URL


def fetch_models() -> List[tuple[str, Optional[str]]]:
    """Sync fetch of text-generation models for the dropdown."""
    choices: List[tuple[str, Optional[str]]] = [("Default", None)]
    key = _api_key()
    if not key:
        return choices
    try:
        resp = httpx.get(
            f"{_base_url()}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=10,
        )
        resp.raise_for_status()
        _CHAT_TYPES = {"text-generation", "image-text-to-text"}
        for m in resp.json().get("data", []):
            if m.get("type") in _CHAT_TYPES:
                model_id = m["id"]
                choices.append((model_id, model_id))
    except Exception:
        pass
    return choices


def _request_headers() -> Dict[str, str]:
    """Read the key at each prompt, so one set in Settings works without a restart."""
    key = _api_key()
    if not key:
        raise RuntimeError(
            "Albert API key not configured. Set it in "
            "Settings → Plugins → Albert, or via ALBERT_API_KEY env var."
        )
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


class AlbertBackend:
    display_name = "Albert"
    model_choices: List[tuple[str, Optional[str]]] = [("Default", None)]
    supports_sessions = False
    # workspace AGENTS.md; class default keeps partially-built
    # instances (tests, __new__) renderable
    _guidance: str = ""

    def __init__(self, ctx: BackendContext):
        # No key check here: a raise escapes the agent dock's construction and
        # fails the load() of every other agent plugin. ask() reports it instead.
        self._base_url = _base_url()
        self._tools_defs = _build_openai_tools(ctx.tools)
        self._handlers: Dict[str, callable] = {
            t["name"]: t["handler"] for t in ctx.tools
        }
        self._gated_names = {t["name"] for t in ctx.tools if t.get("gated")}
        self._confirm_cb = ctx.confirm_cb
        self._write_mode = ctx.write_mode
        # tolerated missing: BackendContext gained `guidance` in SciQLop 0.13
        self._guidance = getattr(ctx, "guidance", "")
        self._tempdir = Path(ctx.tempdir)
        self._tempdir.mkdir(parents=True, exist_ok=True)
        self._model: Optional[str] = None
        self._history: List[dict] = []
        self._answering: Optional[asyncio.Task] = None

    async def ask(
        self, prompt: str, image_paths: Optional[List[str]] = None
    ) -> AsyncIterator[StreamBlock]:
        self._answering = asyncio.current_task()
        try:
            async for block in self._answer(prompt):
                yield block
        except BaseException:
            self._history = _closed_after_interruption(self._history)
            raise
        finally:
            self._answering = None

    async def _answer(self, prompt: str) -> AsyncIterator[StreamBlock]:
        headers = _request_headers()
        self._history.append({"role": "user", "content": prompt})

        while True:
            assistant_text_parts: List[str] = []
            tool_calls: List[dict] = []

            request_body = self._build_request()
            url = f"{self._base_url}/chat/completions"

            async for block in _stream_sse(
                url, headers, request_body, assistant_text_parts, tool_calls
            ):
                yield block

            assistant_text = "".join(assistant_text_parts)
            tool_calls = [
                tc for tc in tool_calls
                if (tc.get("function", {}).get("name") or "").strip()
            ]

            if not tool_calls:
                self._history.append({"role": "assistant", "content": assistant_text})
                break

            for tc in tool_calls:
                if not tc["id"]:
                    tc["id"] = f"call_{uuid.uuid4().hex[:24]}"

            self._history.append({
                "role": "assistant",
                "content": assistant_text or None,
                "tool_calls": [
                    {"id": tc["id"], "type": "function", "function": tc["function"]}
                    for tc in tool_calls
                ],
            })

            for tc in tool_calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"])
                except json.JSONDecodeError:
                    args = {}

                yield ToolActivityBlock(tool_name=name, tool_input=args, tool_use_id=tc["id"])
                result, images = await self._execute_tool(name, args)
                yield ToolActivityBlock(tool_use_id=tc["id"], result=result)
                self._history.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result,
                })
                for img in images:
                    yield img

    async def reset(self) -> None:
        self._history.clear()

    async def cancel(self) -> None:
        if self._answering is not None:
            self._answering.cancel()

    def current_session_id(self) -> Optional[str]:
        return None

    async def resume(self, session_id: str) -> None:
        pass

    async def set_model(self, model: Optional[str]) -> None:
        self._model = model

    def set_write_mode(self, mode: str) -> None:
        self._write_mode = mode

    @property
    def _allow_writes(self) -> bool:
        return self._write_mode not in (AgentWriteMode.NONE, AgentWriteMode.NONE.value)

    async def list_slash_commands(self) -> List[str]:
        return []

    def list_sessions(self) -> List[SessionEntry]:
        return []

    def load_session(self, session_id: str, image_tempdir: Path) -> List[ChatMessage]:
        return []

    def _build_request(self) -> dict:
        model = self._model
        if not model:
            model = next((mid for _, mid in self.model_choices if mid), None)
        if not model:
            raise RuntimeError("no model selected — set one via the dropdown")
        settings = AlbertSettings()
        req = {
            "model": model,
            "messages": [{"role": "system", "content": _system_prompt(self._guidance, self._allow_writes)}] + self._history,
            "stream": True,
            "tools": self._tools_defs,
            "tool_choice": "auto",
            "temperature": settings.temperature,
            "top_p": settings.top_p,
        }
        if settings.max_completion_tokens > 0:
            req["max_completion_tokens"] = settings.max_completion_tokens
        return req

    async def _execute_tool(
        self, name: str, args: dict
    ) -> tuple[str, List[ImageBlock]]:
        images: List[ImageBlock] = []

        if name in self._gated_names:
            mode = self._write_mode
            if mode == AgentWriteMode.NONE:
                return (
                    "write actions disabled — ask user to enable write actions",
                    images,
                )
            if mode == AgentWriteMode.YOLO:
                pass  # auto-approved
            elif self._confirm_cb:
                try:
                    allowed = await _ask_user(self._confirm_cb, name, args)
                except Exception as e:
                    return f"approval callback failed: {e}", images
                if not allowed:
                    return "user denied the tool call", images
            else:
                return "no approval callback available", images

        handler = self._handlers.get(name)
        if handler is None:
            return f"unknown tool: {name}", images

        try:
            result = handler(args)
            if asyncio.iscoroutine(result):
                result = await result
        except Exception as e:
            return f"{type(e).__name__}: {e}", images

        if isinstance(result, dict) and "content" in result:
            text_parts = []
            for item in result["content"]:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text":
                    text_parts.append(item.get("text", ""))
                elif item.get("type") == "image":
                    path = write_b64_image(
                        item.get("data"),
                        item.get("mimeType", "image/png"),
                        self._tempdir,
                        prefix="tool",
                    )
                    if path:
                        images.append(ImageBlock(path=path))
            return "\n".join(text_parts) or "OK", images

        return str(result), images


async def _ask_user(confirm, name: str, args: dict) -> bool:
    """SciQLop 0.15 wants to know that the tool is its own: it then offers to allow it for the whole conversation."""
    if "sciqlop_tool" in inspect.signature(confirm).parameters:
        return await confirm(name, args, sciqlop_tool=True)
    return await confirm(name, args)


def _closed_after_interruption(history: List[dict]) -> List[dict]:
    """The API refuses a history where a tool call has no result, or where nobody answered the last question."""
    whole = list(history)
    results = {m["tool_call_id"] for m in whole if m["role"] == "tool"}
    for i, message in enumerate(whole):
        if any(call["id"] not in results for call in message.get("tool_calls") or []):
            whole = whole[:i]
            break
    if whole and whole[-1]["role"] != "assistant":
        whole.append({"role": "assistant", "content": "(interrupted)"})
    return whole


def _build_openai_tools(tools: List[dict]) -> List[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        }
        for t in tools
    ]


async def _stream_sse(
    url: str,
    headers: dict,
    body: dict,
    out_text: List[str],
    out_tool_calls: List[dict],
) -> AsyncIterator[TextBlock]:
    """Stream OpenAI-shaped SSE. Yields text blocks as they arrive; also
    collects assistant text and tool-call deltas into the given lists.

    Uses *sync* httpx in a worker thread and bridges chunks to the async
    side through an asyncio.Queue. This avoids the anyio 'cancel scope in
    a different task' noise that httpx.AsyncClient produces under qasync.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    sentinel: object = object()
    error_holder: List[BaseException] = []

    def put(item) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, item)

    def consume_line(line: str) -> None:
        if not line.startswith("data: "):
            return
        data = line[6:]
        if data.strip() == "[DONE]":
            return
        chunk = json.loads(data)
        choices = chunk.get("choices", [])
        if not choices:
            return
        delta = choices[0].get("delta", {})
        if "content" in delta and delta["content"]:
            out_text.append(delta["content"])
            put(TextBlock(text=delta["content"]))
        if "tool_calls" in delta:
            for tc_delta in delta["tool_calls"]:
                idx = tc_delta["index"]
                while len(out_tool_calls) <= idx:
                    out_tool_calls.append(
                        {"id": "", "function": {"name": "", "arguments": ""}}
                    )
                tc = out_tool_calls[idx]
                if tc_delta.get("id"):
                    tc["id"] = tc_delta["id"]
                fn = tc_delta.get("function", {})
                if "name" in fn:
                    tc["function"]["name"] += fn["name"]
                if "arguments" in fn:
                    tc["function"]["arguments"] += fn["arguments"]

    def blocking_reader() -> None:
        try:
            with httpx.Client(timeout=120) as client:
                with client.stream("POST", url, headers=headers, json=body) as resp:
                    if resp.status_code >= 400:
                        payload = resp.read()
                        raise httpx.HTTPStatusError(
                            f"{resp.status_code}: {payload.decode(errors='replace')}",
                            request=resp.request,
                            response=resp,
                        )
                    for line in resp.iter_lines():
                        consume_line(line)
        except BaseException as e:
            error_holder.append(e)
        finally:
            put(sentinel)

    future = loop.run_in_executor(None, blocking_reader)
    try:
        while True:
            item = await queue.get()
            if item is sentinel:
                break
            yield item
    finally:
        try:
            await future
        except BaseException:
            pass

    if error_holder:
        raise error_holder[0]
