"""Mistral Vibe backend for SciQLop's agent chat dock, over ACP.

All transport, tool-serving, streaming, permission and session machinery
lives in `SciQLop.components.agents.acp`; this module supplies only what is
Vibe-specific: the `vibe-acp` command and its model list. Vibe keeps the user's
sign-in; the chat offers it over ACP when Vibe asks for one.

Vibe cannot share the workspace venv (it pins agent-client-protocol and mcp
versions SciQLop can't use). plugin.json declares it as a workspace tool, which
SciQLop installs with uv on demand; older SciQLop has no such hook, so Vibe is
then looked up where `uv tool install` puts it.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import List, Optional

from SciQLop.components.agents.acp import AcpAgentBackend
from SciQLop.components.agents.acp.sessions import acp_config_options

try:
    from SciQLop.components.workspaces.backend.tools import tool_command
except ImportError:  # SciQLop without workspace tools
    tool_command = None

COMMAND = "vibe-acp"
_DEFAULT_MODEL_CHOICES: List[tuple[str, Optional[str]]] = [
    ("Default (Mistral Vibe)", None),
]
_asked_for_models: set[str] = set()  # the Vibe programs asked: a signed-out one names none, and each time takes seconds


class VibeBackend(AcpAgentBackend):
    display_name = "Mistral Vibe"
    model_choices: List[tuple[str, Optional[str]]] = list(_DEFAULT_MODEL_CHOICES)
    supports_sessions = True
    cli_label = "Mistral Vibe"

    def acp_command(self) -> List[str]:
        exe = vibe_acp()
        if exe is None:
            raise RuntimeError("vibe-acp not found: install Mistral Vibe first "
                               "(`uv tool install --python 3.13 mistral-vibe`), then sign in from the chat.")
        return [exe]

    def check_prerequisites(self) -> None:
        # With workspace tools, a missing Vibe raises ToolMissing here: the dock catches it
        # from this constructor and offers the install. Older SciQLop let an exception from
        # here fail every later agent plugin's load(), so stay lenient there; acp_command()
        # is then the gate, at spawn time, and its error shows in the chat.
        exe = vibe_acp()
        if exe is not None and exe not in _asked_for_models:
            VibeBackend.model_choices = fetch_models()  # Vibe arrived after load: just installed


def _uv_tool_bin_dirs() -> List[Path]:
    """Where `uv tool install` puts commands, in uv's own order of precedence."""
    dirs = [os.environ.get("UV_TOOL_BIN_DIR"), os.environ.get("XDG_BIN_HOME")]
    if xdg_data := os.environ.get("XDG_DATA_HOME"):
        dirs.append(str(Path(xdg_data).parent / "bin"))
    return [Path(d) for d in dirs if d] + [Path.home() / ".local" / "bin"]


def vibe_acp() -> Optional[str]:
    """Absolute path to vibe-acp. PATH alone is not enough: an app started from the macOS
    Dock or Finder gets a minimal PATH without ~/.local/bin, where uv puts tool commands."""
    if tool_command is not None:
        try:
            return tool_command(COMMAND)  # raises ToolMissing until the dock installs it
        except LookupError:
            pass  # no active plugin declares it, e.g. loaded from a folder outside the registry
    if found := shutil.which(COMMAND):
        return found
    name = COMMAND + (".exe" if os.name == "nt" else "")
    candidates = (folder / name for folder in _uv_tool_bin_dirs())
    return next((str(c) for c in candidates if c.is_file() and os.access(c, os.X_OK)), None)


def fetch_models() -> List[tuple[str, Optional[str]]]:
    """Model dropdown choices, asked of Vibe itself through a throwaway ACP session.

    Vibe 3 takes its models from Mistral's catalogue, merged with the user's
    `~/.vibe/config.toml`; asking it avoids re-deriving that merge here.
    """
    choices = list(_DEFAULT_MODEL_CHOICES)
    try:
        exe = vibe_acp()
    except Exception:  # ToolMissing: not installed in this workspace yet
        return choices
    if exe is None:
        return choices
    _asked_for_models.add(exe)
    models = acp_config_options([exe]).get("model", [])
    return choices + [(label, value) for label, value in models if value]
