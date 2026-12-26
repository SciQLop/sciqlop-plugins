"""Chooses one of SciQLop's catalogs: grouped by folder, and found by typing words of its name."""
from __future__ import annotations

from collections import defaultdict
from html import escape
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QModelIndex, QRegularExpression, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QToolButton, QTreeView, QVBoxLayout, QWidget)

from . import catalog

_PATH = Qt.UserRole
_SEARCHED = Qt.UserRole + 1
_TO_THE_TREE = (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown)
_FEW = 30


def _place(path: str) -> str:
    """Its folder, or its provider when it has none."""
    provider, *folders, _ = path.split("//")
    return " / ".join(folders) or provider


def _name(path: str) -> str:
    return path.rsplit("//", 1)[-1]


def _without_provider(path: str) -> str:
    return f"{_place(path)} / {_name(path)}"


def _tooltip(path: str) -> str:
    """Names come from other people: they are not to be read as HTML."""
    return f"<span>{escape(_without_provider(path))}</span>"


def _by_folder(paths: list[str]) -> list[tuple[str, list[str]]]:
    """My own first, then in alphabetical order."""
    folders = defaultdict(list)
    for path in dict.fromkeys(paths):
        folders[path.rsplit("//", 1)[0]].append(path)
    ordered = sorted(folders.items(), key=lambda f: (not f"{f[0]}//".startswith(f"{catalog.DEFAULT_PROVIDER}//"), f[0].lower()))
    return [(_place(inside[0]), sorted(inside, key=lambda p: _name(p).lower())) for _, inside in ordered]


def _catalog_item(path: str) -> QStandardItem:
    item = QStandardItem(_name(path))
    item.setData(path, _PATH)
    item.setData(_without_provider(path), _SEARCHED)
    item.setToolTip(_tooltip(path))
    return item


def _model(paths: list[str]) -> QStandardItemModel:
    model = QStandardItemModel()
    for place, inside in _by_folder(paths):
        folder = QStandardItem(f"{place}  ({len(inside)})")
        folder.setFlags(Qt.ItemIsEnabled)
        folder.appendRows([_catalog_item(path) for path in inside])
        model.appendRow(folder)
    return model


def _every_word(typed: str) -> QRegularExpression:
    words = "".join(f"(?=.*{QRegularExpression.escape(word)})" for word in typed.split())
    return QRegularExpression(f"^{words}.", QRegularExpression.CaseInsensitiveOption)


class CatalogChooser(QDialog):
    chosen = Signal(str)
    """The path of the catalog."""

    def __init__(self, paths: list[str], title: str, verb: str, hint: str = "", current: Optional[str] = None,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._total = len(set(paths))
        self.search = QLineEdit(placeholderText="Type words of its name or folder", clearButtonEnabled=True)
        self.search.setAccessibleName("Search catalogs")
        self.search.installEventFilter(self)
        self.search.textChanged.connect(self._filter)
        self.tree = self._make_tree(_model(paths))
        self.hint = QLabel(hint, wordWrap=True)
        self.hint.setVisible(bool(hint))
        self.count = QLabel()
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self._accept = self.buttons.addButton(verb, QDialogButtonBox.AcceptRole)
        self._accept.setDefault(True)
        self.buttons.accepted.connect(self._choose)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        for widget in (self.hint, self.search, self.tree, self.count, self.buttons):
            layout.addWidget(widget)
        self.resize(620, 560)
        self._filter("")
        self._select(current)

    def _make_tree(self, model: QStandardItemModel) -> QTreeView:
        tree = QTreeView(headerHidden=True, uniformRowHeights=True, textElideMode=Qt.ElideMiddle)
        tree.setAccessibleName("Catalogs")
        tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._found = QSortFilterProxyModel(self, recursiveFilteringEnabled=True, filterRole=_SEARCHED)
        model.setParent(self._found)
        self._found.setSourceModel(model)
        tree.setModel(self._found)
        tree.selectionModel().currentChanged.connect(self._show_choice)
        tree.doubleClicked.connect(self._choose)
        return tree

    def _folders(self) -> list[QModelIndex]:
        return [self._found.index(i, 0) for i in range(self._found.rowCount())]

    def _filter(self, typed: str) -> None:
        self._found.setFilterRegularExpression(_every_word(typed) if typed.strip() else QRegularExpression())
        folders = self._folders()
        found = sum(self._found.rowCount(f) for f in folders)
        if typed.strip() or found <= _FEW:
            self.tree.expandAll()
        else:
            self.tree.collapseAll()
            self.tree.expand(folders[0])
        self.tree.setCurrentIndex(self._found.index(0, 0, folders[0]) if typed.strip() and folders else QModelIndex())
        self.count.setText(self._count_text(found))
        self._show_choice()

    def _count_text(self, found: int) -> str:
        if not self._total:
            return "No catalog yet. Those of the archives come shortly after SciQLop starts."
        if not found:
            return "No catalog has all these words."
        return f"{self._total} catalogs" if found == self._total else f"{found} of {self._total} catalogs"

    def _select(self, path: Optional[str]) -> None:
        for folder in self._folders():
            for index in (self._found.index(i, 0, folder) for i in range(self._found.rowCount(folder))):
                if path is not None and index.data(_PATH) == path:
                    self.tree.setCurrentIndex(index)
                    self.tree.scrollTo(index, QAbstractItemView.PositionAtCenter)

    def path(self) -> Optional[str]:
        return self.tree.currentIndex().data(_PATH)

    def _show_choice(self, *_) -> None:
        self._accept.setEnabled(self.path() is not None)

    def _choose(self, *_) -> None:
        path = self.path()
        if path is not None:
            self.accept()
            self.chosen.emit(path)

    def eventFilter(self, watched, event: QEvent) -> bool:
        """The arrows move in the tree while typing."""
        if event.type() == QEvent.KeyPress and event.key() in _TO_THE_TREE:
            QApplication.sendEvent(self.tree, event)
            return True
        return super().eventFilter(watched, event)


class _ElidedButton(QPushButton):
    """As wide as it is given, however long its text."""

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._full = ""

    def show_text(self, text: str) -> None:
        self._full = text
        self._elide()

    def _elide(self) -> None:
        room = self.width() - 2 * self.fontMetrics().horizontalAdvance("mm")
        self.setText(self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, room).replace("&", "&&"))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()


class CatalogField(QWidget):
    """The chosen catalog, or none."""
    changed = Signal()

    def __init__(self, paths: Callable[[], list[str]], title: str, nothing: str, hint: str = "",
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._paths, self._title, self._nothing, self._hint = paths, title, nothing, hint
        self.button = _ElidedButton()
        self.button.clicked.connect(self._open)
        self.clear = QToolButton(text="Clear", autoRaise=True)
        self.clear.setAccessibleName(f"{title}: {nothing}")
        self.clear.clicked.connect(lambda: self.choose(None))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.button, 1)
        layout.addWidget(self.clear)
        self.choose(None)

    def path(self) -> Optional[str]:
        return self._path

    def choose(self, path: Optional[str]) -> None:
        self._path = path
        shown = self._nothing if path is None else _name(path)
        self.button.show_text(shown)
        self.button.setAccessibleName(f"{self._title}: {shown}")
        self.button.setToolTip(self._hint if path is None else _tooltip(path))
        self.clear.setVisible(path is not None)
        self.changed.emit()

    def _open(self) -> None:
        self.chooser = CatalogChooser(self._paths(), title=self._title, verb="Choose", hint=self._hint, current=self._path,
                                      parent=self)
        self.chooser.chosen.connect(self.choose)
        self.chooser.open()
