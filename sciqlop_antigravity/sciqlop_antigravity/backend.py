"""Antigravity CLI backend for SciQLop's agent chat dock, over ACP (`agy acp`, agy >= 1.5).

Google replaced Gemini CLI with Antigravity CLI for free and Google One accounts on
2026-06-18. All transport, tool-serving, streaming, permission and session machinery
lives in `SciQLop.components.agents.acp`; this module only finds `agy` and asks it for
its models. Auth belongs to the CLI: the user runs `agy` once and signs in with Google.

agy is a native binary from Google's installer script, which SciQLop's workspace tools
(uv only) can't run, so the user installs it.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import List, Optional

from SciQLop.components.agents.acp import AcpAgentBackend
from SciQLop.components.agents.acp.sessions import acp_config_options

# The installer's default is ~/.local/bin: like these, missing from the PATH of an app started from the macOS Dock.
SYSTEM_BINS = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
_DEFAULT_MODEL_CHOICES: List[tuple[str, Optional[str]]] = [("Default (Antigravity)", None)]


class AntigravityBackend(AcpAgentBackend):
    display_name = "Antigravity"
    model_choices: List[tuple[str, Optional[str]]] = list(_DEFAULT_MODEL_CHOICES)
    # simplify: agy 1.5 documents session/resume but not session/list; turn on once a live check shows a list.
    supports_sessions = False
    cli_label = "Antigravity CLI"

    def acp_command(self) -> List[str]:
        command = agy_command()
        if command is None:
            raise RuntimeError("agy not found: install the Antigravity CLI first (https://antigravity.google/cli), "
                               "then run `agy` once to sign in with Google.")
        return command

    def check_prerequisites(self) -> None:
        # Lenient on purpose: AcpAgentBackend.__init__ calls this, and raising here fails the
        # load() of every later agent plugin. acp_command() is the gate, and its error shows in the chat.
        return None


def _find_agy() -> Optional[str]:
    name = "agy.exe" if os.name == "nt" else "agy"
    if found := shutil.which(name):
        return found
    folders = [Path.home() / ".local" / "bin", *SYSTEM_BINS]
    return next((str(f / name) for f in folders if (f / name).is_file() and os.access(f / name, os.X_OK)), None)


def agy_command() -> Optional[List[str]]:
    agy = _find_agy()
    return [agy, "acp"] if agy else None


def fetch_models() -> List[tuple[str, Optional[str]]]:
    """Model dropdown choices, asked of agy through a throwaway ACP session: agy >= 1.5.1 offers
    every model the account has, which only it knows."""
    command = agy_command()
    if command is None:
        return list(_DEFAULT_MODEL_CHOICES)
    models = acp_config_options(command).get("model", [])
    return _DEFAULT_MODEL_CHOICES + [(label, value) for label, value in models if value]
