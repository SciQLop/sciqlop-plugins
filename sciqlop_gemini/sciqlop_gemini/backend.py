"""Gemini CLI backend for SciQLop's agent chat dock, over ACP (`gemini --acp`).

All transport, tool-serving, streaming, permission and session machinery lives
in `SciQLop.components.agents.acp`; this module only finds the CLI. Auth belongs
to the CLI: the user runs `gemini` once and signs in with Google (free tier).

Gemini CLI is a Node.js script that SciQLop's workspace tools can't install yet
(uv only), so the user installs it with npm or Homebrew.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import List, Optional

from SciQLop.components.agents.acp import AcpAgentBackend

NPM_PACKAGE = "@google/gemini-cli"
# Where npm and Homebrew put `gemini`, all missing from the PATH of an app started from the macOS Dock.
SYSTEM_BINS = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
_USER_BINS = (".npm-global/bin", ".local/bin", "bin")


class GeminiBackend(AcpAgentBackend):
    display_name = "Gemini"
    # simplify: Gemini announces its models and switches them through ACP's older session/set_model,
    # which the agent-client-protocol 0.12 SciQLop uses no longer has. "Default" is Gemini's auto
    # choice (Pro or Flash per request). Add a list once SciQLop speaks that call.
    model_choices: List[tuple[str, Optional[str]]] = [("Default (Gemini CLI)", None)]
    supports_sessions = False  # it can load a chat but not list them
    cli_label = "Gemini CLI"

    def acp_command(self) -> List[str]:
        command = gemini_command()
        if command is None:
            raise RuntimeError(f"gemini not found: install Gemini CLI first (`npm install -g {NPM_PACKAGE}` "
                               "or `brew install gemini-cli`), then run `gemini` once to sign in.")
        return command

    def check_prerequisites(self) -> None:
        # Lenient on purpose: AcpAgentBackend.__init__ calls this, and raising here fails the
        # load() of every later agent plugin. acp_command() is the gate, and its error shows in the chat.
        return None


def _script(exe: Path) -> Path:
    """The script to give node: npm's Windows shims (.cmd/.ps1) can't be spawned without a shell."""
    if exe.suffix.lower() in (".cmd", ".ps1", ".bat"):
        return exe.parent / "node_modules" / "@google" / "gemini-cli" / "bundle" / "gemini.js"
    return exe


def _find_gemini() -> Optional[Path]:
    if found := shutil.which("gemini"):
        return Path(found)
    folders = [*SYSTEM_BINS, *(Path.home() / sub for sub in _USER_BINS)]
    return next((f / "gemini" for f in folders if (f / "gemini").is_file() and os.access(f / "gemini", os.X_OK)),
                None)


def gemini_command() -> Optional[List[str]]:
    """argv running Gemini in ACP mode. It is a Node.js script: run it with the node installed beside
    it (npm and Homebrew both do that) or on PATH, since its `#!/usr/bin/env node` fails on a Dock PATH."""
    exe = _find_gemini()
    if exe is None:
        return None
    script = _script(exe)
    beside = exe.parent / ("node.exe" if os.name == "nt" else "node")
    node = str(beside) if beside.is_file() else shutil.which("node")
    return [node, str(script), "--acp"] if node else [str(script), "--acp"]
