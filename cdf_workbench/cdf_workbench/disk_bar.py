"""Says that the open file was changed or deleted by another program, and what can be done."""
from __future__ import annotations
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

_MESSAGES = {
    "changed": "This file changed on disk since it was opened. What is shown is the version opened.",
    "deleted": "This file was deleted or moved. What is shown is the version opened.",
}


class DiskBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("DiskBar { background-color: rgba(231, 163, 62, 50); }")
        self._label = QLabel()
        self._label.setWordWrap(True)
        self.reload_button = QPushButton("Reload")
        self.compare_button = QPushButton("See what changed")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self._label, 1)
        layout.addWidget(self.compare_button)
        layout.addWidget(self.reload_button)
        self.hide()

    @property
    def text(self) -> str:
        return self._label.text()

    def show_state(self, state: str) -> None:
        self._label.setText(_MESSAGES.get(state, ""))
        for button in (self.reload_button, self.compare_button):
            button.setEnabled(state == "changed")
        self.setVisible(state in _MESSAGES)
