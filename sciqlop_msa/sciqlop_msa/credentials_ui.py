"""Login form for the MSA data server: in SciQLop's settings and as a dialog from the MSA menu."""
import logging
import threading

from pydantic import Field
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)
from SciQLop.components.settings import SettingsCategory
from SciQLop.components.settings.backend import ConfigEntry
from SciQLop.components.settings.ui.settings_delegates import SettingDelegate, register_widget

from . import credentials

log = logging.getLogger(__name__)

_STATUS_TEXT = {200: "Login accepted by the server.", 401: "The server refused this login or password."}


class CredentialsForm(QWidget):
    _checked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._login = QLineEdit(placeholderText="login")
        self._password = QLineEdit(placeholderText="password", echoMode=QLineEdit.EchoMode.Password)
        self._test = QPushButton("Test")
        self._save = QPushButton("Save")
        self._status = QLabel(wordWrap=True)
        self._build_layout()
        self._test.clicked.connect(self._start_check)
        self._save.clicked.connect(self._save_login)
        self._checked.connect(self._show_check_result)
        self._login.setText(credentials.saved_login() or "")
        self._status.setText(credentials.status_text())

    def _build_layout(self):
        fields = QFormLayout()
        fields.addRow("Login", self._login)
        fields.addRow("Password", self._password)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self._test)
        buttons.addWidget(self._save)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(fields)
        layout.addLayout(buttons)
        layout.addWidget(self._status)

    def _typed(self) -> tuple[str, str] | None:
        login, password = self._login.text().strip(), self._password.text()
        if login and password:
            return login, password
        self._status.setText("Type both the login and the password.")
        return None

    def _start_check(self):
        if (typed := self._typed()) is None:
            return
        self._test.setEnabled(False)
        self._status.setText("Checking with the server…")
        threading.Thread(target=self._check, args=typed, daemon=True).start()

    def _check(self, login: str, password: str):
        try:
            status = credentials.check_login(login, password)
            message = _STATUS_TEXT.get(status, f"Unexpected answer from the server: HTTP {status}.")
        except Exception as e:
            message = f"Could not reach {credentials.MSA_HOST}: {type(e).__name__}."
        try:
            self._checked.emit(message)
        except RuntimeError:  # the form was closed while the request ran
            pass

    def _show_check_result(self, message: str):
        self._test.setEnabled(True)
        self._status.setText(message)

    def _save_login(self):
        if (typed := self._typed()) is None:
            return
        try:
            path = credentials.save_credentials(*typed)
        except (OSError, ValueError) as e:
            self._status.setText(f"Could not save: {e}")
            return
        self._password.clear()
        log.info("MSA login saved in %s", path)
        try:
            credentials.apply_to_speasy()
        except Exception:
            log.exception("Saved the MSA login, but Speasy did not reload it")
            self._status.setText(credentials.status_text() + " Restart SciQLop to use it.")
            return
        self._status.setText(credentials.status_text() + " MSA products are reloaded.")


@register_widget("msa_credentials")
class CredentialsDelegate(SettingDelegate):
    """Saves to the netrc file itself, so the settings field never holds the login."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(CredentialsForm())

    def get_value(self):
        return ""

    def set_value(self, value):
        pass


class MSASettings(ConfigEntry):
    category = SettingsCategory.PLUGINS
    subcategory = "MSA BepiColombo"

    data_server_login: str = Field(
        default="",
        description=f"Your login for {credentials.MSA_HOST}, where the MSA data lives. "
                    "It is saved in your .netrc file, where Speasy looks for it.",
        json_schema_extra={"widget": "msa_credentials"},
    )


class CredentialsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MSA data server login")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"The MSA data is not public. Ask the MSA team at LPP for a login to\n"
                                f"{credentials.MSA_HOST}. It is saved in your .netrc file."))
        layout.addWidget(CredentialsForm())
        layout.addWidget(buttons)
