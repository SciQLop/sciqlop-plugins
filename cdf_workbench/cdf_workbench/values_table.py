"""The values of a variable as the file holds them, one row per record."""
from __future__ import annotations
from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget

from .edits import cell_text
from .quality import Limit, invalid_masks

_MISSING_COLOR = QColor("#8a8f98")
_OUT_OF_RANGE_COLOR = QColor("#d18a1f")
_COPIED_CELLS = 500_000
_FITTED_COLUMNS = 100
# Qt measures 1000 rows of each column: 5 s for a spectrogram. With 0, all of them when hidden.
_MEASURED_ROWS = 30


def _as_rows(values: np.ndarray, single_record: bool) -> np.ndarray:
    """A single record has no time to read along: its own first dimension makes the rows."""
    if single_record and values.ndim > 1:
        values = values[0]
    return values.reshape(len(values), int(np.prod(values.shape[1:])))


def _run_starts(mask: np.ndarray) -> np.ndarray:
    starts = mask.copy()
    starts[1:] &= ~mask[:-1]
    return starts


class ValuesModel(QAbstractTableModel):
    def __init__(self, values: np.ndarray, times: Optional[np.ndarray] = None, labels: Sequence[str] = (),
                 fill_value=None, valid_min: Limit = None, valid_max: Limit = None, parent=None):
        super().__init__(parent)
        single = len(values) == 1
        self._column_shape = values.shape[2 if single else 1:]
        self._values = _as_rows(values, single)
        self._times = None if single else times
        self._labels = labels
        masks = invalid_masks(values, fill_value, valid_min, valid_max) if values.dtype.kind in "iuf" else ()
        self._missing, self._out_of_range = (
            [_as_rows(mask, single) for mask in masks] or [np.zeros(self._values.shape, dtype=bool)] * 2)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self._values.shape[0]

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self._values.shape[1]

    @property
    def missing_count(self) -> int:
        return int(np.count_nonzero(self._missing))

    @property
    def out_of_range_count(self) -> int:
        return int(np.count_nonzero(self._out_of_range))

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        cell = index.row(), index.column()
        if role == Qt.DisplayRole:
            return cell_text(self._values[cell])
        if role == Qt.TextAlignmentRole and self._values.dtype.kind in "iuf":
            return Qt.AlignRight | Qt.AlignVCenter
        if role == Qt.ToolTipRole:
            return self._problem(cell)
        if role == Qt.ForegroundRole:
            return (QBrush(_MISSING_COLOR) if self._missing[cell]
                    else QBrush(_OUT_OF_RANGE_COLOR) if self._out_of_range[cell] else None)
        return None

    def _problem(self, cell: tuple[int, int]) -> Optional[str]:
        if self._missing[cell]:
            return "Missing (NaN)" if self._values[cell] != self._values[cell] else "Missing (FILLVAL)"
        return "Outside VALIDMIN and VALIDMAX" if self._out_of_range[cell] else None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        count = self.rowCount() if orientation == Qt.Vertical else self.columnCount()
        if role != Qt.DisplayRole or not 0 <= section < count:
            return None
        if orientation == Qt.Vertical:
            return str(section if self._times is None else self._times[section])
        if len(self._labels) == self.columnCount():
            return self._labels[section]
        return ", ".join(str(i) for i in np.unravel_index(section, self._column_shape)) or "value"

    def next_problem(self, row: int, column: int) -> Optional[tuple[int, int]]:
        """Where the next run of missing or out-of-range values starts, from the top again at the end."""
        cells = np.flatnonzero(_run_starts(self._missing) | _run_starts(self._out_of_range))
        if not cells.size:
            return None
        after = np.searchsorted(cells, row * self.columnCount() + column, side="right")
        return tuple(int(i) for i in divmod(cells[after % cells.size], self.columnCount()))

    def text_of(self, top: int, left: int, bottom: int, right: int) -> str:
        return "\n".join("\t".join(cell_text(v) for v in row)
                         for row in self._values[top:bottom + 1, left:right + 1])


class _CopyingTable(QTableView):
    def __init__(self, copy, parent=None):
        super().__init__(parent)
        self._copy = copy

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            self._copy()
        else:
            super().keyPressEvent(event)


def _count(number: int, noun: str) -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}".replace(",", " ")


class ValuesTable(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.summary = QLabel()
        self.next_button = QPushButton("Next problem")
        self.next_button.setToolTip("Go to the next missing or out-of-range value")
        self.next_button.clicked.connect(self._go_to_next_problem)
        self.view = _CopyingTable(self._copy_selection)
        self.view.horizontalHeader().setResizeContentsPrecision(_MEASURED_ROWS)
        bar = QHBoxLayout()
        bar.addWidget(self.summary, 1)
        bar.addWidget(self.next_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.view)

    def show_model(self, model: ValuesModel) -> None:
        previous = self.view.model()
        model.setParent(self)
        self.view.setModel(model)
        if previous is not None:
            previous.deleteLater()
        if model.columnCount() <= _FITTED_COLUMNS:
            self.view.resizeColumnsToContents()
        self.summary.setText(self._summary_of(model))
        self.next_button.setEnabled(bool(model.missing_count + model.out_of_range_count))

    def clear(self) -> None:
        self.show_model(ValuesModel(np.empty((0, 0))))
        self.summary.clear()

    @staticmethod
    def _summary_of(model: ValuesModel) -> str:
        parts = [f"{_count(model.rowCount(), 'row')} × {_count(model.columnCount(), 'column')}"]
        parts += [f"{count:,} {what}".replace(",", " ") for count, what in
                  ((model.missing_count, "missing"), (model.out_of_range_count, "out of range")) if count]
        return " · ".join(parts)

    def _go_to_next_problem(self) -> None:
        current = self.view.currentIndex()
        row, column = (current.row(), current.column()) if current.isValid() else (0, -1)
        found = self.view.model().next_problem(row, column)
        if found is not None:
            self.view.setCurrentIndex(self.view.model().index(*found))

    def _copy_selection(self) -> None:
        """The rectangle around the selection, as text a spreadsheet can read."""
        ranges = self.view.selectionModel().selection()
        if ranges.isEmpty():
            return
        top, left = min(r.top() for r in ranges), min(r.left() for r in ranges)
        bottom, right = max(r.bottom() for r in ranges), max(r.right() for r in ranges)
        if (bottom - top + 1) * (right - left + 1) > _COPIED_CELLS:
            self.summary.setText("Too many values to copy: use Export data… in the Plot menu")
            return
        QGuiApplication.clipboard().setText(self.view.model().text_of(top, left, bottom, right))
