"""The "History…" window: a project's or a catalogue's saved versions, with Restore, Name and
Copy as a new project."""
from __future__ import annotations

import asyncio

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QInputDialog, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from .history import ProjectHistory, Version
from .sharing_dialog import _row, _settle, _table, describe

COLUMNS = ["When", "Who", "Name", "Changes"]


def ask_text(parent, title: str, label: str, text: str = "") -> str | None:
    value, ok = QInputDialog.getText(parent, title, label, text=text)
    return value.strip() if ok else None


def confirm(parent, title: str, question: str) -> bool:
    return QMessageBox.question(parent, title, question) == QMessageBox.StandardButton.Yes


class HistoryDialog(QDialog):
    def __init__(self, history: ProjectHistory, title: str, on_copied=None, parent=None):
        super().__init__(parent)
        self._history = history
        self._versions: list[Version] = []
        self._on_copied = on_copied
        self.setWindowTitle(f"History: {title}")
        self.resize(640, 420)

        self._table = _table(COLUMNS)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._status = QLabel()
        self._status.setWordWrap(True)
        scope = "this catalogue" if history.catalogue else "the project"
        self._buttons = {
            "restore": (QPushButton("Restore"), f"Make {scope} as it was at the selected version"),
            "name": (QPushButton("Name…"), "Give the selected version a name, or take it away"),
            "copy": (QPushButton("Copy as new project…"), "A new project of yours holding the selected version"),
        }
        for key, (button, tip) in self._buttons.items():
            button.setToolTip(tip)
            button.clicked.connect(getattr(self, f"_{key}_selected"))
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self._table)
        layout.addWidget(self._status)
        layout.addWidget(_row(*(b for b, _ in self._buttons.values()), refresh, close))

    # ---- running server calls ----

    def _run(self, coroutine, then=None) -> None:
        task = asyncio.ensure_future(_settle(coroutine))
        task.add_done_callback(lambda done: self._finish(done.result(), then))

    def _finish(self, result, then) -> None:
        if isinstance(result, Exception):
            self._status.setText(f"Refused: {describe(result)}")
        elif then is not None:
            then(result)

    def refresh(self) -> None:
        self._run(self._history.load(), self.show_versions)

    # ---- actions on a version ----

    def _selected(self) -> Version | None:
        rows = self._table.selectionModel().selectedRows()
        return self._versions[rows[0].row()] if rows else None

    def restore(self, version: Version) -> None:
        self._status.clear()
        self._run(self._history.restore(version.id),
                  lambda _: (self._status.setText(f"Restored version {version.id}."), self.refresh()))

    def name(self, version: Version, name: str) -> None:
        self._status.clear()
        self._run(self._history.name(version.id, name), lambda _: self.refresh())

    def copy(self, version: Version, name: str) -> None:
        self._status.clear()
        self._run(self._history.copy(version.id, name), lambda project_id: self._copied(project_id, name))

    def _copied(self, project_id: str, name: str) -> None:
        self._status.setText(f"Copied to the new project '{name}'.")
        if self._on_copied is not None:
            self._on_copied(project_id, name)

    def _restore_selected(self) -> None:
        version = self._selected()
        if version and confirm(self, "Restore", f"Restore version {version.id} ({version.when:%Y-%m-%d %H:%M})? "
                                                "Later changes stay in the history."):
            self.restore(version)

    def _name_selected(self) -> None:
        version = self._selected()
        name = ask_text(self, "Name version", "Name (empty to remove):", version.name) if version else None
        if name is not None:
            self.name(version, name)

    def _copy_selected(self) -> None:
        version = self._selected()
        name = ask_text(self, "Copy as new project", "New project name:") if version else None
        if name:
            self.copy(version, name)

    # ---- showing versions ----

    def show_versions(self, versions: list[Version]) -> None:
        self._versions = versions
        self._table.setRowCount(len(versions))
        for row, version in enumerate(versions):
            for column, text in enumerate((f"{version.when:%Y-%m-%d %H:%M}", version.who, version.name,
                                           version.changes)):
                self._table.setItem(row, column, QTableWidgetItem(text))
        if not versions:
            self._status.setText("No saved version yet.")

    def rows(self) -> list[tuple[str, ...]]:
        return [tuple(self._table.item(row, column).text() for column in range(len(COLUMNS)))
                for row in range(self._table.rowCount())]

    def status_text(self) -> str:
        return self._status.text()


def show_history_dialog(session, project_id: str, title: str, catalogue: str | None = None,
                        on_copied=None, parent=None) -> HistoryDialog:
    dialog = HistoryDialog(ProjectHistory(session, project_id, catalogue), title, on_copied, parent)
    dialog.show()
    dialog.refresh()
    return dialog
