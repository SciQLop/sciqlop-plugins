"""What the CLI says of its sign-in."""
from __future__ import annotations

import json
import subprocess
from typing import Optional


def auth_status(cli: str, timeout: float = 15) -> Optional[dict]:
    """None when it cannot tell (it would not start)."""
    try:
        answer = subprocess.run([cli, "auth", "status", "--json"], capture_output=True, text=True, timeout=timeout)
        status = json.loads(answer.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return status if isinstance(status, dict) else None


def login_status(cli: str) -> Optional[bool]:
    status = auth_status(cli)
    return None if status is None else bool(status.get("loggedIn"))


def is_subscription(status: Optional[dict]) -> bool:
    """A Pro, Max, Team or Enterprise plan: the answers aren't billed one by one."""
    return bool(status) and status.get("authMethod") == "claude.ai"
