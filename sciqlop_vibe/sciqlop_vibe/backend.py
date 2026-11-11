"""Mistral Vibe backend for SciQLop's agent chat dock, over ACP.

All transport, tool-serving, streaming, permission and session machinery
lives in `SciQLop.components.agents.acp`; this module supplies only what is
Vibe-specific: the `vibe-acp` command and its model list. Auth belongs to the
CLI: the user runs `vibe --setup` once, nothing to configure in SciQLop.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import List, Optional

from SciQLop.components.agents.acp import AcpAgentBackend
from SciQLop.components.agents.acp.sessions import acp_config_options

COMMAND = "vibe-acp"
_DEFAULT_MODEL_CHOICES: List[tuple[str, Optional[str]]] = [
    ("Default (Mistral Vibe)", None),
]


class VibeBackend(AcpAgentBackend):
    display_name = "Mistral Vibe"
    model_choices: List[tuple[str, Optional[str]]] = list(_DEFAULT_MODEL_CHOICES)
    supports_sessions = True
    cli_label = "Mistral Vibe"

    def acp_command(self) -> List[str]:
        exe = vibe_acp()
        if exe is None:
            raise RuntimeError("vibe-acp not found: install Mistral Vibe first "
                               "(`uv tool install --python 3.13 mistral-vibe`, then `vibe --setup`).")
        return [exe]

    def check_prerequisites(self) -> None:
        # Deliberately lenient, like KimiBackend: AcpAgentBackend.__init__ calls this,
        # and raising here fails the load() of this and every later agent plugin.
        # acp_command() is the gate, at spawn time, and its error shows in the chat.
        return None


def _uv_tool_bin_dirs() -> List[Path]:
    """Where `uv tool install` puts commands, in uv's own order of precedence."""
    dirs = [os.environ.get("UV_TOOL_BIN_DIR"), os.environ.get("XDG_BIN_HOME")]
    if xdg_data := os.environ.get("XDG_DATA_HOME"):
        dirs.append(str(Path(xdg_data).parent / "bin"))
    return [Path(d) for d in dirs if d] + [Path.home() / ".local" / "bin"]


def vibe_acp() -> Optional[str]:
    """Absolute path to vibe-acp. PATH alone is not enough: an app started from the macOS
    Dock or Finder gets a minimal PATH without ~/.local/bin, where uv puts tool commands."""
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
    exe = vibe_acp()
    if exe is None:
        return choices
    models = acp_config_options([exe]).get("model", [])
    return choices + [(label, value) for label, value in models if value]
