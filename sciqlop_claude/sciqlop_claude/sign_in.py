"""Sign in to Claude from SciQLop, without a terminal.

The dialog drives the CLI's own ``claude auth login``. The CLI opens the browser and waits for
its answer on localhost. When the browser cannot reach back (a blocked port, another machine),
the page shows a code instead: the dialog has a field for it, sent to the CLI's input. The CLI
keeps the sign-in in ``~/.claude``, where the chat's CLI reads it.
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Optional

import shiboken6
from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

_LINK = re.compile(r"https://\S+")

_INTRO = (
    "The Claude assistant uses your Claude account: a Pro, Max, Team or Enterprise plan.<br><br>"
    "Press <b>Sign in</b>: your browser opens the Claude sign-in page. Sign in there and authorize "
    "Claude Code. This window closes by itself when it is done."
)


def login_status(cli: str, timeout: float = 15) -> Optional[bool]:
    """Whether the CLI has a sign-in; None when it cannot tell (it would not start)."""
    try:
        answer = subprocess.run([cli, "auth", "status", "--json"], capture_output=True, text=True, timeout=timeout)
        return bool(json.loads(answer.stdout).get("loggedIn"))
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None


class SignInDialog(QDialog):
    def __init__(self, cli: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sign in to Claude")
        self._output = ""
        intro = QLabel(_INTRO)
        intro.setWordWrap(True)
        self._link = QLabel()
        self._link.setOpenExternalLinks(True)
        self._link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self._link.setWordWrap(True)
        self._code = QLineEdit()
        self._code.setPlaceholderText("Code shown by the page, if it shows one")
        self._code.returnPressed.connect(lambda: self.send_code(self._code.text()))
        self._send = QPushButton("Send code")
        self._send.clicked.connect(lambda: self.send_code(self._code.text()))
        self._status = QLabel()
        self._status.setWordWrap(True)
        self._start = QPushButton("Sign in")
        self._start.setDefault(True)
        self._start.clicked.connect(self.start)
        close = QPushButton("Not now")
        close.clicked.connect(self.reject)
        self._process = QProcess(self)
        self._process.setProgram(cli)
        self._process.setArguments(["auth", "login"])
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._process.readyReadStandardOutput.connect(self._read_output)
        self._process.finished.connect(self._finished)
        self._process.errorOccurred.connect(self._failed_to_start)
        self._lay_out(intro, close)
        self._show_code_row(False)
        self.setMinimumWidth(self.fontMetrics().averageCharWidth() * 60)  # wrapped text squeezed to a column

    def _lay_out(self, intro, close) -> None:
        code_row = QHBoxLayout()
        code_row.addWidget(self._code)
        code_row.addWidget(self._send)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(close)
        buttons.addWidget(self._start)
        layout = QVBoxLayout(self)
        for widget in (intro, self._link):
            layout.addWidget(widget)
        layout.addLayout(code_row)
        layout.addWidget(self._status)
        layout.addLayout(buttons)

    def _show_code_row(self, shown: bool) -> None:
        for widget in (self._code, self._send):
            widget.setVisible(shown)

    def start(self) -> None:
        if self._process.state() != QProcess.ProcessState.NotRunning:
            return
        self._output = ""
        self._link.clear()
        self._status.setText("Waiting for the browser…")
        self._start.setEnabled(False)
        self._process.start()

    def send_code(self, code: str) -> None:
        if code.strip() and self._process.state() == QProcess.ProcessState.Running:
            self._process.write((code.strip() + "\n").encode())
            self._status.setText("Checking the code…")

    def _read_output(self) -> None:
        self._output += bytes(self._process.readAllStandardOutput()).decode(errors="replace")
        found = _LINK.search(self._output)
        if found and not self._link.text():
            url = found.group(0)
            self._link.setText(f'If no page opened, <a href="{url}">open the sign-in page</a>. '
                               f"If the page shows a code, paste it below.")
            self._show_code_row(True)
            self.adjustSize()

    def _finished(self, exit_code: int, _status) -> None:
        if exit_code == 0:
            self.accept()
            return
        last = next((line for line in reversed(self._output.splitlines()) if line.strip()), "")
        self._ended(f"The sign-in did not finish: {last or f'the sign-in program stopped ({exit_code})'}")

    def _failed_to_start(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._ended(f"The sign-in program could not start: {self._process.errorString()}")

    def _ended(self, text: str) -> None:
        self._status.setText(text)
        self._start.setText("Start again")
        self._start.setEnabled(True)
        self._show_code_row(False)

    def reject(self) -> None:
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(2000)
        super().reject()

    def link_text(self) -> str:
        return self._link.text()

    def status_text(self) -> str:
        return self._status.text()

    def start_button_text(self) -> str:
        return self._start.text()


_open: Optional[SignInDialog] = None


def offer_sign_in(parent, cli: str) -> SignInDialog:
    """One dialog at a time: the chat offers it when it opens, and again on each refused reply."""
    global _open
    if _open is not None and shiboken6.isValid(_open) and _open.isVisible():
        _open.raise_()
        return _open
    _open = SignInDialog(cli, parent)
    _open.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    _open.show()
    return _open
