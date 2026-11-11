"""Mistral Vibe backend for SciQLop's agent chat dock, over ACP.

All transport, tool-serving, streaming, permission and session machinery
lives in `SciQLop.components.agents.acp`; this module supplies only what is
Vibe-specific: the `vibe-acp` command and its model list. Auth belongs to the
CLI: the user runs `vibe --setup` once, nothing to configure in SciQLop.
"""
from __future__ import annotations

import shutil
from typing import List, Optional

from SciQLop.components.agents.acp import AcpAgentBackend
from SciQLop.components.agents.acp.sessions import acp_config_options

COMMAND = ["vibe-acp"]
_DEFAULT_MODEL_CHOICES: List[tuple[str, Optional[str]]] = [
    ("Default (Mistral Vibe)", None),
]


class VibeBackend(AcpAgentBackend):
    display_name = "Mistral Vibe"
    model_choices: List[tuple[str, Optional[str]]] = list(_DEFAULT_MODEL_CHOICES)
    supports_sessions = True
    cli_label = "Mistral Vibe"

    def acp_command(self) -> List[str]:
        if shutil.which(COMMAND[0]) is None:
            raise RuntimeError("vibe-acp not found on PATH: install Mistral Vibe first "
                               "(`uv tool install --python 3.13 mistral-vibe`, then `vibe --setup`).")
        return list(COMMAND)

    def check_prerequisites(self) -> None:
        # Deliberately lenient, like KimiBackend: AcpAgentBackend.__init__ calls this,
        # and raising here fails the load() of this and every later agent plugin.
        # acp_command() is the gate, at spawn time, and its error shows in the chat.
        return None


def fetch_models() -> List[tuple[str, Optional[str]]]:
    """Model dropdown choices, asked of Vibe itself through a throwaway ACP session.

    Vibe 3 takes its models from Mistral's catalogue, merged with the user's
    `~/.vibe/config.toml`; asking it avoids re-deriving that merge here.
    """
    choices = list(_DEFAULT_MODEL_CHOICES)
    if shutil.which(COMMAND[0]) is None:
        return choices
    models = acp_config_options(list(COMMAND)).get("model", [])
    return choices + [(label, value) for label, value in models if value]
