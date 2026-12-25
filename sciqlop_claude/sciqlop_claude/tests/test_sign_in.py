"""Signing in to Claude from SciQLop, without a terminal.

The dialog drives the CLI's own `claude auth login`: the CLI opens the browser and waits for
its answer; when the browser cannot reach back, the page shows a code to paste in SciQLop.
"""
import sys
import textwrap
import time
from unittest.mock import MagicMock

import pytest

from SciQLop.components.agents import backend as _agents_backend

pytestmark = pytest.mark.skipif(isinstance(_agents_backend, MagicMock), reason="SciQLop is stubbed in this environment")

LINK = "https://claude.ai/oauth/authorize?code=true&state=abc"


@pytest.fixture
def fake_cli(tmp_path):
    """Prints what `claude auth login` prints, then succeeds when the pasted code is right."""
    script = tmp_path / "claude"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys
        print("Opening browser to sign in…")
        print("If the browser didn't open, visit:")
        print("{LINK}")
        print("Paste code here if prompted > ", end="", flush=True)
        code = sys.stdin.readline().strip()
        print("Login successful." if code == "good" else "Invalid code")
        sys.exit(0 if code == "good" else 1)
        """))
    script.chmod(0o755)
    return str(script)


def _wait(predicate, seconds=10.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + seconds
    while not predicate() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return predicate()


def test_the_dialog_shows_the_link_and_sends_the_pasted_code(fake_cli):
    from sciqlop_claude.sign_in import SignInDialog
    dialog = SignInDialog(fake_cli)
    dialog.start()
    assert _wait(lambda: LINK in dialog.link_text())
    dialog.send_code("good")
    assert _wait(lambda: dialog.result() == dialog.DialogCode.Accepted)


def test_a_failed_sign_in_says_so_and_can_start_again(fake_cli):
    from sciqlop_claude.sign_in import SignInDialog
    dialog = SignInDialog(fake_cli)
    dialog.start()
    assert _wait(lambda: LINK in dialog.link_text())
    dialog.send_code("wrong")
    assert _wait(lambda: "did not finish" in dialog.status_text())
    assert "Invalid code" in dialog.status_text() and dialog.start_button_text() == "Start again"
    dialog.reject()


def test_login_status_reads_the_cli_answer(monkeypatch):
    from sciqlop_claude import cli_auth as sign_in
    answers = {"loggedIn": True}
    monkeypatch.setattr(sign_in.subprocess, "run", lambda *a, **k: MagicMock(stdout=sign_in.json.dumps(answers)))
    assert sign_in.login_status("claude") is True
    answers["loggedIn"] = False
    assert sign_in.login_status("claude") is False
    monkeypatch.setattr(sign_in.subprocess, "run", MagicMock(side_effect=OSError("no such file")))
    assert sign_in.login_status("claude") is None


def test_a_reply_refused_for_authentication_offers_to_sign_in(monkeypatch):
    from claude_agent_sdk.types import AssistantMessage, TextBlock
    from sciqlop_claude import backend as mod
    offered = []
    monkeypatch.setattr(mod, "_offer_sign_in_later", lambda backend: offered.append(backend))
    backend = mod.ClaudeBackend.__new__(mod.ClaudeBackend)
    message = AssistantMessage(content=[TextBlock(text="Not logged in · Please run /login")], model="<synthetic>",
                               error="authentication_failed")
    blocks = backend._decode_message(message)
    assert offered == [backend] and blocks  # the CLI's text still shows
