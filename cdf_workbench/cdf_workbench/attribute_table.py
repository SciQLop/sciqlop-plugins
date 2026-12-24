"""The attributes of all variables side by side, to see what is missing or differs, and set it at once."""
from __future__ import annotations
from collections import Counter
from functools import reduce
from math import prod
from typing import Iterable, Optional

import pycdfpp
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton, QTableView,
    QVBoxLayout, QWidget,
)

from .document import Attribute, Document, DocumentSession
from .edits import format_value, parse_value, remove_variable_attribute, set_variable_attribute
from .presentation import row_label, tooltip
from .tree_model import build_variable_info

_FACTS = ("Variable", "Type", "Size")
_ABSENT, _EMPTY, _NOTHING_COLOR = "—", "(empty)", QBrush(QColor("#8a8f98"))
# Qt measures 1000 rows of each column otherwise.
_MEASURED_ROWS = 30
_SORT_ROLE = Qt.UserRole
_WIDEST_COLUMN = 260
# ISTP: these are values of the variable, so they have its type.
_OF_THE_VARIABLE_TYPE = {"FILLVAL", "VALIDMIN", "VALIDMAX", "SCALEMIN", "SCALEMAX"}

CellText = tuple[str, str, str]  # variable, attribute, text


def table_columns(doc: Document) -> list[str]:
    """The attributes most variables have come first."""
    return [name for name, _ in Counter(name for _, var in doc.items() for name in var.attributes).most_common()]


def attribute_type_for(doc: Document, variable: str, attribute: str) -> pycdfpp.DataType:
    """Its own, or for a new attribute the one it should have."""
    if (own := doc[variable].attributes.get(attribute)) is not None:
        return own.type
    if attribute in _OF_THE_VARIABLE_TYPE:
        return doc[variable].type
    used = Counter(var.attributes[attribute].type for _, var in doc.items() if attribute in var.attributes)
    return used.most_common(1)[0][0] if used else pycdfpp.DataType.CDF_CHAR


def _text(doc: Document, variable: str, attribute: str) -> str:
    value = doc[variable].attributes.get(attribute)
    return "" if value is None else format_value(value.value)


def _with_text(doc: Document, cell: CellText) -> Document:
    variable, attribute, text = cell
    data_type = attribute_type_for(doc, variable, attribute)
    try:
        value = Attribute(parse_value(text, data_type), data_type)
    except ValueError as e:
        raise ValueError(f"{attribute} of {variable}: {e}") from None
    present = attribute if attribute in doc[variable].attributes else None
    return set_variable_attribute(doc, variable, present, attribute, value)


class AttributeTableModel(QAbstractTableModel):
    def __init__(self, table: "AttributeTable"):
        super().__init__(table)
        self._table = table
        self.refresh()

    def refresh(self) -> None:
        self.beginResetModel()
        self._doc = self._table.session.document
        self._names = list(self._doc.keys())
        self._headers = [*_FACTS, *self._table.columns]
        self.endResetModel()

    def follow_edit(self) -> None:
        """Keeps the selection and the scroll position when only cells changed."""
        document = self._table.session.document
        if list(document.keys()) != self._names or [*_FACTS, *self._table.columns] != self._headers:
            self.refresh()
            return
        self._doc = document
        self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1))

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._names)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal and 0 <= section < len(self._headers):
            return self._headers[section]
        return None

    def cell(self, index: QModelIndex) -> tuple[str, Optional[str]]:
        """(variable, attribute), without attribute for the first columns."""
        attribute = self._headers[index.column()] if index.column() >= len(_FACTS) else None
        return self._names[index.row()], attribute

    def _shown(self, index: QModelIndex) -> str:
        name, attribute = self.cell(index)
        if attribute is not None:
            return _text(self._doc, name, attribute)
        var = self._doc[name]
        return (name, var.type.name, row_label(build_variable_info(name, var)))[index.column()]

    def _nothing(self, index: QModelIndex) -> str:
        """What to show when there is no text: an attribute can be absent, or there and empty."""
        name, attribute = self.cell(index)
        if attribute is None or self._shown(index).strip():
            return ""
        return _EMPTY if attribute in self._doc[name].attributes else _ABSENT

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        name, attribute = self.cell(index)
        if role == Qt.EditRole:
            return self._shown(index)
        if role == Qt.DisplayRole:
            return self._nothing(index) or self._shown(index)
        if role == _SORT_ROLE:
            is_size = attribute is None and _FACTS[index.column()] == "Size"
            return prod(self._doc[name].shape) if is_size else self._shown(index).lower()
        if attribute is None:
            return None
        if role == Qt.ForegroundRole:
            return _NOTHING_COLOR if self._nothing(index) else None
        if role == Qt.ToolTipRole:
            missing = {_ABSENT: f"{name} has no {attribute}", _EMPTY: f"{attribute} of {name} is empty"}
            return missing.get(self._nothing(index)) or tooltip(self._shown(index)[:2000])
        return None

    def flags(self, index):
        flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        editable = index.isValid() and self.cell(index)[1] is not None and "\n" not in self._shown(index)
        return flags | Qt.ItemIsEditable if editable else flags

    def setData(self, index, value, role=Qt.EditRole) -> bool:
        name, attribute = self.cell(index)
        if role != Qt.EditRole or attribute is None:
            return False
        return self._table.write([(name, attribute, value)])


class _Table(QTableView):
    def __init__(self, on_key: dict, parent=None):
        super().__init__(parent)
        self._on_key = on_key

    def keyPressEvent(self, event):
        action = next((action for key, action in self._on_key.items() if event.matches(key)), None)
        if action is None:
            super().keyPressEvent(event)
        else:
            action()


class AttributeTable(QWidget):
    """Follows the edits of its file, wherever they are made."""
    variable_chosen = Signal(str)

    def __init__(self, session: DocumentSession, parent=None):
        super().__init__(parent)
        self.session = session
        self._added: list[str] = []
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter variables by name…")
        self.filter.setClearButtonEnabled(True)
        self._set = QPushButton("Set selected cells…")
        self._set.setToolTip("Give the same value to every selected cell")
        self._set.clicked.connect(self._ask_and_fill)
        self._add = QPushButton("Add column…")
        self._add.setToolTip("An attribute no variable has yet")
        self._add.clicked.connect(self._ask_and_add_column)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #e94560;")
        self.message.hide()

        self._model = AttributeTableModel(self)
        self._proxy = QSortFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)
        self._proxy.setSortRole(_SORT_ROLE)
        self._proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.filter.textChanged.connect(self._proxy.setFilterFixedString)
        self.view = self._build_view()

        bar = QHBoxLayout()
        bar.addWidget(self.filter, 1)
        bar.addWidget(self._set)
        bar.addWidget(self._add)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.message)
        layout.addWidget(self.view)
        session.changed.connect(self._model.follow_edit)

    def _build_view(self) -> QTableView:
        view = _Table({QKeySequence.Copy: self.copy_selection, QKeySequence.Paste: self.paste,
                       QKeySequence.Delete: self.delete_selection})
        view.setModel(self._proxy)
        view.setSortingEnabled(True)
        view.sortByColumn(-1, Qt.AscendingOrder)  # the order of the file
        view.verticalHeader().hide()
        view.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        view.setContextMenuPolicy(Qt.CustomContextMenu)
        view.customContextMenuRequested.connect(self._show_menu)
        view.doubleClicked.connect(self._on_double_click)
        view.horizontalHeader().setResizeContentsPrecision(_MEASURED_ROWS)
        view.horizontalHeader().setMaximumSectionSize(_WIDEST_COLUMN)
        view.resizeColumnsToContents()
        view.horizontalHeader().setMaximumSectionSize(-1)
        return view

    @property
    def columns(self) -> list[str]:
        used = table_columns(self.session.document)
        return used + [name for name in self._added if name not in used]

    def _say(self, problem: str = "") -> None:
        self.message.setText(problem)
        self.message.setVisible(bool(problem))

    def write(self, cells: Iterable[CellText]) -> bool:
        """All of them in one undoable edit, or none. True when something changed."""
        document = self.session.document
        changed = [cell for cell in cells if cell[2] != _text(document, *cell[:2])]
        if any(not text for _, _, text in changed):
            self._say("Press Delete to remove an attribute")
            return False
        return bool(changed) and self._apply(lambda d: reduce(_with_text, changed, d))

    def _apply(self, edit) -> bool:
        try:
            self.session.apply(edit)
        except ValueError as e:
            self._say(str(e))
            return False
        self._say()
        return True

    def _selected(self) -> list[tuple[str, str]]:
        cells = (self._model.cell(self._proxy.mapToSource(index)) for index in self.view.selectedIndexes())
        return [(name, attribute) for name, attribute in cells if attribute is not None]

    def fill_selection(self, text: str) -> None:
        self.write([(name, attribute, text) for name, attribute in self._selected()])

    def delete_selection(self) -> None:
        document = self.session.document
        present = [(name, attribute) for name, attribute in self._selected() if attribute in document[name].attributes]
        if present:
            self._apply(lambda d: reduce(lambda doc, cell: remove_variable_attribute(doc, *cell), present, d))

    def _selected_rectangle(self) -> Optional[tuple[int, int, int, int]]:
        """top, left, bottom, right"""
        indexes = self.view.selectedIndexes()
        if not indexes:
            return None
        rows, columns = [i.row() for i in indexes], [i.column() for i in indexes]
        return min(rows), min(columns), max(rows), max(columns)

    def copy_selection(self) -> None:
        if (rectangle := self._selected_rectangle()) is None:
            return
        top, left, bottom, right = rectangle
        rows = ([self._proxy.index(r, c).data(Qt.EditRole) for c in range(left, right + 1)] for r in range(top, bottom + 1))
        QGuiApplication.clipboard().setText("\n".join("\t".join(row) for row in rows))

    def paste(self) -> None:
        """Tab separated rows, from the first selected cell. Empty cells are left as they are."""
        if (rectangle := self._selected_rectangle()) is None:
            return
        top, left, _, _ = rectangle
        cells = []
        for r, line in enumerate(QGuiApplication.clipboard().text().splitlines()):
            for c, text in enumerate(line.split("\t")):
                index = self._proxy.index(top + r, left + c)
                if text and index.isValid() and (cell := self._model.cell(self._proxy.mapToSource(index)))[1]:
                    cells.append((*cell, text))
        self.write(cells)

    def add_column(self, name: str) -> None:
        name = name.strip()
        if not name or name in self.columns:
            return
        if name in self.session.document.attributes:
            self._say(f"{name} is already a global attribute")
            return
        self._added.append(name)
        self._model.refresh()
        self.view.scrollTo(self._proxy.index(0, self._proxy.columnCount() - 1))

    def _ask_and_fill(self) -> None:
        cells = self._selected()
        if not cells:
            self._say("Select the cells to set first")
            return
        text, ok = QInputDialog.getText(self, "Set selected cells", f"Value for {len(cells)} cells:",
                                        text=_text(self.session.document, *cells[0]))
        if ok:
            self.fill_selection(text)

    def _ask_and_add_column(self) -> None:
        name, ok = QInputDialog.getText(self, "Add column", "Name of the attribute:")
        if ok:
            self.add_column(name)

    def _show_menu(self, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Set selected cells…", self._ask_and_fill)
        menu.addAction("Copy", self.copy_selection)
        menu.addAction("Paste", self.paste)
        menu.addAction("Delete", self.delete_selection)
        menu.exec(self.view.viewport().mapToGlobal(pos))

    def _on_double_click(self, index: QModelIndex) -> None:
        name, attribute = self._model.cell(self._proxy.mapToSource(index))
        if attribute is None:
            self.variable_chosen.emit(name)

    def release(self) -> None:
        """As every tab. Nothing runs in the background here."""
