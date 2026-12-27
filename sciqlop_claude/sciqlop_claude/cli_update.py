"""Newer versions of Claude Code: an outdated one lacks the latest models. It updates itself in a terminal
only, never when SciQLop runs it."""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import NamedTuple, Optional

_PUBLISHED = "https://registry.npmjs.org/-/package/@anthropic-ai/claude-code/dist-tags"
_CHANNELS = ("latest", "stable")


class Homebrew(NamedTuple):
    brew: str
    package: str


class Update(NamedTuple):
    program: str
    installed: str
    latest: str


def available(cli: str) -> Optional[Update]:
    """None when up to date, or when it cannot tell. Blocks: runs the CLI and asks the network."""
    try:
        installed, latest = version(cli), _published()[_channel(cli)]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None
    return Update("Claude Code", installed, latest) if _numbers(latest) > _numbers(installed) else None


def install(cli: str, bundled: bool) -> None:
    """The CLI knows how it was installed, but leaves updates to Homebrew when that's how. The copy inside the SDK's package can't be replaced: Claude Code
    is then installed for the user, where the chat looks first. Raises with what to tell the user."""
    before = version(cli)
    done = subprocess.run(_update_command(cli, bundled), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=900)
    said = next((line.strip() for line in reversed(done.stdout.splitlines()) if line.strip()), "")
    if done.returncode:
        raise RuntimeError(said or f"the update stopped ({done.returncode})")
    if not bundled and version(cli) == before:
        raise RuntimeError(f"Claude Code is still {before}. {said}".strip())


def _update_command(cli: str, bundled: bool) -> list[str]:
    homebrew = _homebrew(cli)
    if homebrew is not None:
        return [homebrew.brew, "upgrade", "--cask", homebrew.package]
    return [cli, "install" if bundled else "update"]


def _homebrew(cli: str) -> Optional[Homebrew]:
    """Homebrew links bin/claude to <prefix>/Caskroom/<package>/<version>/claude."""
    path = Path(cli).resolve()
    caskroom = next((folder for folder in path.parents if folder.name == "Caskroom"), None)
    if caskroom is None:
        return None
    return Homebrew(str(caskroom.parent / "bin" / "brew"), path.relative_to(caskroom).parts[0])


def version(cli: str) -> str:
    answer = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=15).stdout
    found = re.search(r"\d+(\.\d+)+", answer)
    if found is None:
        raise ValueError(f"no version in {answer!r}")
    return found.group(0)


def _published() -> dict:
    with urllib.request.urlopen(_PUBLISHED, timeout=10) as answer:
        return json.load(answer)


def _channel(cli: str) -> str:
    homebrew = _homebrew(cli)
    if homebrew is None:
        return _chosen_channel()
    return "latest" if homebrew.package.endswith("@latest") else "stable"


def _chosen_channel() -> str:
    """The one Claude Code itself updates from."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    try:
        chosen = json.loads((Path(folder) / "settings.json").read_text(encoding="utf-8")).get("autoUpdatesChannel")
    except (OSError, ValueError, AttributeError):
        chosen = None
    return chosen if chosen in _CHANNELS else "latest"


def _numbers(text: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", text.split("-")[0]))
