"""The files of a folder and their problems. They are listed first, and read only when the user asks."""
from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Any, Callable, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton, QSplitter, QTableView,
    QVBoxLayout, QWidget,
)

from .background import LatestOnly
from .export import write_folder_problems
from .folder_check import FileResult, FolderChecker, FoundFile, ProblemGroup, cdf_files, group_problems
from .memory import format_bytes
from .presentation import count_of, tooltip

_SORT_ROLE = Qt.UserRole
_REGROUP_MS = 300
_NAMED_IN_TOOLTIP = 15
_SEVERITIES = {"ERROR": ("Error", "#e94560"), "WARNING": ("Warning", "#d18a1f"), "INFO": ("Info", "#888888")}
_NO_ASTRALINT = "AstraLint is not installed: ISTP was not checked, only that files open and their times"


@dataclass(frozen=True)
class Column:
    title: str
    text: Callable[[Any], str]
    sort: Callable[[Any], Any] = None  # by text otherwise
    width: int = 90
    color: Callable[[Any], Optional[str]] = lambda row: None


class Rows(QAbstractTableModel):
    def __init__(self, columns: list[Column], hint: Callable[[Any], str], parent):
        super().__init__(parent)
        self.columns, self._hint = columns, hint
        self.rows: list = []

    def set_rows(self, rows: list) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal and 0 <= section < len(self.columns):
            return self.columns[section].title
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row, column = self.rows[index.row()], self.columns[index.column()]
        if role == Qt.DisplayRole:
            return column.text(row)
        if role == _SORT_ROLE:
            return column.sort(row) if column.sort else column.text(row).lower()
        if role == Qt.ToolTipRole:
            return tooltip(self._hint(row))
        if role == Qt.ForegroundRole and (color := column.color(row)):
            return QBrush(QColor(color))
        return None

    def update_row(self, row: int) -> None:
        self.dataChanged.emit(self.index(row, 0), self.index(row, self.columnCount() - 1))


def _table(model: Rows, widest: str, parent: QWidget) -> QTableView:
    proxy = QSortFilterProxyModel(parent)
    proxy.setSourceModel(model)
    proxy.setSortRole(_SORT_ROLE)
    table = QTableView()
    table.setModel(proxy)
    table.setSortingEnabled(True)
    table.sortByColumn(-1, Qt.AscendingOrder)
    table.verticalHeader().hide()
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.ElideMiddle)  # the end of a file name tells it from the others
    for i, column in enumerate(model.columns):
        table.setColumnWidth(i, column.width)
        if column.title == widest:
            table.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch)
    return table


class FolderCheckView(QWidget):
    open_requested = Signal(str, str)  # path, variable to select

    def __init__(self, folder: str, parent=None):
        super().__init__(parent)
        self.folder = folder
        self._results: dict[str, FileResult] = {}
        self._reading: set[str] = set()
        self._row_of: dict[str, int] = {}
        self._is_checking = False
        self._listing = LatestOnly(self)
        self._closed = False
        self._checker = FolderChecker(self)
        self._checker.reading.connect(self._on_reading)
        self._checker.checked.connect(self._on_checked)
        self._checker.finished.connect(self._show_state)
        self._regroup = QTimer(self, singleShot=True, interval=_REGROUP_MS)
        self._regroup.timeout.connect(self.refresh_problems)
        self._build()
        self.refresh()

    def _build(self) -> None:
        self.files = Rows(self._file_columns(), self._file_hint, self)
        self.problems = Rows(self._problem_columns(), self._problem_hint, self)
        self.files_table, self.problems_table = _table(self.files, "File", self), _table(self.problems, "Problem", self)
        self.files_table.selectionModel().selectionChanged.connect(self.refresh_problems)
        self.files_table.doubleClicked.connect(self._open_file)
        self.problems_table.doubleClicked.connect(self._open_problem)
        self.problems_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.problems_table.customContextMenuRequested.connect(self._show_menu)

        self.subfolders = QCheckBox("Include subfolders")
        self.subfolders.toggled.connect(self.refresh)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setToolTip("List the files again. Those that did not change stay checked.")
        self.refresh_button.clicked.connect(self.refresh)
        self.check_button = QPushButton()
        self.check_button.clicked.connect(self._check_or_stop)
        self.export_button = QPushButton("Export as CSV…")
        self.export_button.clicked.connect(self._export)
        self.status, self.problems_title = QLabel(), QLabel()
        for label in (self.status, self.problems_title):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)

        bar = QHBoxLayout()
        for widget in (self.check_button, self.subfolders, self.refresh_button):
            bar.addWidget(widget)
        bar.addStretch(1)
        bar.addWidget(self.export_button)
        below = QWidget()
        below_layout = QVBoxLayout(below)
        below_layout.setContentsMargins(0, 0, 0, 0)
        below_layout.addWidget(self.problems_title)
        below_layout.addWidget(self.problems_table)
        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.files_table)
        splitter.addWidget(below)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.status)
        layout.addWidget(splitter, 1)

    def _file_columns(self) -> list[Column]:
        def count(severity: str) -> Callable[[FoundFile], int]:
            return lambda file: self._results.get(file.path, FileResult()).count(severity)

        def shown(number: Callable[[FoundFile], int]) -> Callable[[FoundFile], str]:
            return lambda file: str(number(file)) if self._state_of(file) == "Checked" else ""
        errors, warnings, remarks = map(count, _SEVERITIES)
        return [Column("File", lambda file: file.name),
                Column("Size", lambda file: format_bytes(file.size), lambda file: file.size),
                Column("Errors", shown(errors), errors), Column("Warnings", shown(warnings), warnings),
                Column("Remarks", shown(remarks), remarks), Column("State", self._state_of, width=130, color=self._state_color)]

    def _problem_columns(self) -> list[Column]:
        return [Column("Files", lambda group: str(len(group.files)), lambda group: len(group.files), 60),
                Column("Severity", lambda group: _SEVERITIES[group.issue.severity][0],
                       lambda group: list(_SEVERITIES).index(group.issue.severity),
                       color=lambda group: _SEVERITIES[group.issue.severity][1]),
                Column("Variable", lambda group: group.issue.target, width=220),
                Column("Problem", lambda group: group.issue.message),
                Column("Rule", lambda group: group.issue.rule, width=120)]

    def _state_of(self, file: FoundFile) -> str:
        if file.path in self._reading:
            return "Reading…"
        result = self._results.get(file.path)
        if result is None:
            return "Not checked"
        return "Can't be read" if result.error else "Checked"

    def _file_hint(self, file: FoundFile) -> str:
        result = self._results.get(file.path)
        return "\n".join([file.path, *([result.error] if result and result.error else [])])

    def _state_color(self, file: FoundFile) -> Optional[str]:
        result = self._results.get(file.path)
        if result is None:
            return _SEVERITIES["INFO"][1]
        return _SEVERITIES["ERROR"][1] if result.error else None

    def _problem_hint(self, group: ProblemGroup) -> str:
        names = [self._name(path) for path in group.files[:_NAMED_IN_TOOLTIP]]
        others = len(group.files) - len(names)
        more = [f"and {count_of(others, 'other')}"] if others else []
        return "\n".join(filter(None, [group.issue.message, group.issue.description, "", *names, *more]))

    def _name(self, path: str) -> str:
        return os.path.relpath(path, self.folder)

    def refresh(self) -> None:
        """Lists the files. It reads none of them."""
        self.stop()
        self._say("Looking for CDF files…")
        self.check_button.setEnabled(False)
        folder, subfolders = self.folder, self.subfolders.isChecked()
        self._listing.run(lambda: cdf_files(folder, subfolders, cancelled=lambda: self._closed), self._on_listed)

    def _on_listed(self, files: Optional[list[FoundFile]], error: Optional[Exception]) -> None:
        if error is not None:
            self._say(f"Can't list {self.folder}: {error}")
            return
        unchanged = {file.path for file in set(files) & set(self.files.rows)}
        self._results = {path: result for path, result in self._results.items() if path in unchanged}
        self.files.set_rows(files)
        self._row_of = {file.path: row for row, file in enumerate(files)}
        self._show_state()
        self.refresh_problems()

    def _pending(self) -> list[str]:
        return [file.path for file in self.files.rows if file.path not in self._results]

    def _check_or_stop(self) -> None:
        if self._is_checking:
            self.stop()
            return
        self._is_checking = True
        self._checker.start(self._pending())
        self._show_progress()

    def stop(self) -> None:
        self._checker.stop()
        self._show_state()

    def _on_reading(self, path: str) -> None:
        self._reading.add(path)
        self.files.update_row(self._row_of[path])

    def _on_checked(self, path: str, result: FileResult) -> None:
        self._reading.discard(path)
        self._results[path] = result
        self.files.update_row(self._row_of[path])
        self._show_progress()
        if not self._regroup.isActive():
            self._regroup.start()

    def _show_progress(self) -> None:
        self.check_button.setText("Stop")
        self.check_button.setEnabled(True)
        self._say(f"{len(self._results)} of {count_of(self.files.rowCount(), 'file')} checked…")

    def _show_state(self) -> None:
        """When no file is being read."""
        self._is_checking = False
        for path in list(self._reading):
            self._reading.discard(path)
            self.files.update_row(self._row_of[path])
        pending = len(self._pending())
        others = "the other file" if pending == 1 else f"the {pending} others"
        all_of_them = "this file" if pending == 1 else f"these {pending} files"
        self.check_button.setText("All checked" if self._results and not pending
                                  else f"Check {others if self._results else all_of_them}")
        self.check_button.setEnabled(pending > 0)
        self.export_button.setEnabled(bool(self._results))
        self._say(self._summary())

    def _summary(self) -> str:
        files = self.files.rows
        if not files:
            return f"No CDF file in {self.folder}"
        if not self._results:
            size = format_bytes(sum(file.size for file in files))
            return f"{count_of(len(files), 'file')} · {size} in {self.folder}. Nothing is read until you click Check."
        results = self._results.values()
        parts = [f"{count_of(len(results), 'file')} checked",
                 _some(sum(result.count("ERROR") > 0 for result in results), "with errors"),
                 _some(sum(bool(result.error) for result in results), "can't be read"),
                 _NO_ASTRALINT if any(not r.istp_checked and not r.error for r in results) else ""]
        return " · ".join(filter(None, parts))

    def _say(self, text: str) -> None:
        self.status.setText(text)

    def _file_at(self, index: QModelIndex) -> FoundFile:
        return self.files.rows[self.files_table.model().mapToSource(index).row()]

    def _group_at(self, index: QModelIndex) -> ProblemGroup:
        return self.problems.rows[self.problems_table.model().mapToSource(index).row()]

    def refresh_problems(self, *_) -> None:
        """Of the selected files, or of all of them."""
        selected = [self._file_at(index) for index in self.files_table.selectionModel().selectedRows()]
        paths = [file.path for file in selected or self.files.rows]
        self.problems.set_rows(group_problems({p: self._results[p] for p in paths if p in self._results}))
        self.problems_title.setText(
            "Problems of all the files checked" if not selected else f"Problems of {selected[0].name}" if len(selected) == 1
            else f"Problems of the {len(selected)} selected files")

    def _open_file(self, index: QModelIndex) -> None:
        self.open_requested.emit(self._file_at(index).path, "")

    def _open_problem(self, index: QModelIndex) -> None:
        """In the first file that has it."""
        group = self._group_at(index)
        self.open_requested.emit(group.files[0], group.issue.target)

    def _show_menu(self, pos) -> None:
        index = self.problems_table.indexAt(pos)
        if index.isValid():
            self._problem_menu(self._group_at(index)).exec(self.problems_table.viewport().mapToGlobal(pos))

    def _problem_menu(self, group: ProblemGroup) -> QMenu:
        menu, url = QMenu(self), group.issue.url
        names = "\n".join(map(self._name, group.files))
        menu.addAction("Copy the problem", lambda: QGuiApplication.clipboard().setText(group.issue.message))
        menu.addAction("Copy the names of its files", lambda: QGuiApplication.clipboard().setText(names))
        if url.startswith("https://"):
            menu.addAction("Read about this rule", lambda: QDesktopServices.openUrl(QUrl(url)))
        return menu

    def _ask_path(self, name: str) -> str:
        return QFileDialog.getSaveFileName(self, "Export", name, "CSV (*.csv)")[0]

    def _export(self) -> None:
        path = self._ask_path(f"{os.path.basename(self.folder) or 'folder'}_problems.csv")
        if not path:
            return
        checked = {file.name: self._results[file.path] for file in self.files.rows if file.path in self._results}
        try:
            write_folder_problems(path, checked)
        except OSError as e:
            self._say(f"Can't write {path}: {e.strerror}")

    def release(self) -> None:
        self._closed = True
        self._listing.cancel()
        self._regroup.stop()
        self._checker.stop()


def _some(number: int, what: str) -> str:
    return f"{number} {what}" if number else ""
