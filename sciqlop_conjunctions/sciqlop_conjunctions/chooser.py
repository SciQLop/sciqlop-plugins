"""Asks for one of SciQLop's catalogs, by typing a part of its name."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QCompleter, QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget

from . import catalog


class CatalogChooser(QDialog):
    def __init__(self, paths: list[str], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Open a catalog")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._paths = {catalog.shown(path): path for path in sorted(paths, key=str.lower)}
        self.box = QComboBox(editable=True)
        self.box.setAccessibleName("Catalog")
        self.box.setInsertPolicy(QComboBox.NoInsert)
        self.box.setMinimumContentsLength(50)
        self.box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.box.addItems(list(self._paths))
        self.box.setCurrentIndex(-1)
        self.box.lineEdit().setPlaceholderText("Type a part of its name")
        self.box.completer().setFilterMode(Qt.MatchContains)
        self.box.completer().setCompletionMode(QCompleter.PopupCompletion)
        buttons = QDialogButtonBox(QDialogButtonBox.Open | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        text = QLabel("A catalog saved from this panel, by you or by a colleague:")
        layout = QVBoxLayout(self)
        for widget in (text, self.box, buttons):
            layout.addWidget(widget)

    def typed(self) -> str:
        return self.box.currentText().strip()

    def path(self) -> Optional[str]:
        return next((path for name, path in self._paths.items() if name.lower() == self.typed().lower()), None)
