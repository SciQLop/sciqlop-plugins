"""The values of a variable as the file holds them, one row per record."""
from __future__ import annotations
import re
from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout, QWidget,
)

from .edits import cell_text
from .presentation import time_problems
from .quality import Limit, TimeReport, invalid_masks

_MISSING_COLOR = QColor("#8a8f98")
_OUT_OF_RANGE_COLOR = QColor("#d18a1f")
_COPIED_CELLS = 500_000
_FITTED_COLUMNS = 100
# Qt measures 1000 rows of each column: 5 s for a spectrogram. With 0, all of them when hidden.
_MEASURED_ROWS = 30
_NOTATIONS = ("Decimal", "Hexadecimal", "Binary")
_ROW_COUNT = re.compile(r"\d+")
_HOUR = re.compile(r"\d{1,2}:\d{2}")
_DATE = re.compile(r"\d{4}-")


def _as_rows(values: np.ndarray, single_record: bool) -> np.ndarray:
    """A single record has no time to read along: its own first dimension makes the rows."""
    if single_record and values.ndim > 1:
        values = values[0]
    return values.reshape(len(values), int(np.prod(values.shape[1:])))


def _run_starts(mask: np.ndarray) -> np.ndarray:
    starts = mask.copy()
    starts[1:] &= ~mask[:-1]
    return starts


def _bits(value: np.integer, notation: str) -> str:
    """As the file holds it: -1 in 16 bits is 0xFFFF."""
    size = value.dtype.itemsize
    number = int(value) & ((1 << 8 * size) - 1)
    return f"0x{number:0{2 * size}X}" if notation == "Hexadecimal" else f"{number:0{8 * size}b}"


def _parsed_time(text: str, first: np.datetime64) -> np.datetime64:
    """An hour alone is on the first day."""
    if _HOUR.match(text):
        text = f"{first.astype('datetime64[D]')}T{text if text[1] != ':' else '0' + text}"
    if not _DATE.match(text):  # numpy reads -1 as a year
        raise ValueError(text)
    return np.datetime64(text.replace(" ", "T"), "ns")


class ValuesModel(QAbstractTableModel):
    def __init__(self, values: np.ndarray, times: Optional[np.ndarray] = None, labels: Sequence[str] = (),
                 fill_value=None, valid_min: Limit = None, valid_max: Limit = None,
                 time_report: Optional[TimeReport] = None, parent=None):
        """`time_report`: when the values are the times of the records."""
        super().__init__(parent)
        self.time_report = time_report
        self._notation = "Decimal"
        single = len(values) == 1
        self._column_shape = values.shape[2 if single else 1:]
        self._values = _as_rows(values, single)
        self._times = None if single else times
        self._labels = labels
        masks = invalid_masks(values, fill_value, valid_min, valid_max) if values.dtype.kind in "iuf" else ()
        self._missing, self._out_of_range = (
            [_as_rows(mask, single) for mask in masks] or [np.zeros(self._values.shape, dtype=bool)] * 2)
        if time_report is not None and not single:
            self._missing, self._out_of_range = self._time_masks(time_report)

    def _time_masks(self, report: TimeReport) -> tuple[np.ndarray, np.ndarray]:
        missing, wrong = np.zeros((2, *self._values.shape), dtype=bool)
        for name, records in report.problems.items():
            (missing if name == "missing" else wrong)[records] = True
        return missing, wrong

    @property
    def is_integer(self) -> bool:
        return self._values.dtype.kind in "iu"

    def set_notation(self, notation: str) -> None:
        self.beginResetModel()
        self._notation = notation
        self.endResetModel()

    def _text(self, value) -> str:
        return cell_text(value) if self._notation == "Decimal" or not self.is_integer else _bits(value, self._notation)

    def record_at(self, text: str) -> int:
        """Of a record number, or the first record from a time on. Raises ValueError, saying why there is none."""
        text = text.strip()
        if _ROW_COUNT.fullmatch(text):
            if int(text) < self.rowCount():
                return int(text)
            raise ValueError(f"The last record is {self.rowCount() - 1}")
        if self._times is None or not self.rowCount():
            raise ValueError(f"{text} is not a record number")
        try:
            time = _parsed_time(text, self._times[0])
        except ValueError:
            raise ValueError(f"{text} is neither a record number nor a time such as 2020-01-31T12:30") from None
        later = np.flatnonzero(self._times >= time)
        if not later.size:
            raise ValueError(f"The last time is {self._times[-1].astype('datetime64[s]')}")
        return int(later[0])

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
            return self._text(self._values[cell])
        if role == Qt.TextAlignmentRole and self._values.dtype.kind in "iuf":
            return Qt.AlignRight | Qt.AlignVCenter
        if role == Qt.ToolTipRole:
            return self._problem(cell)
        if role == Qt.ForegroundRole:
            return (QBrush(_MISSING_COLOR) if self._missing[cell]
                    else QBrush(_OUT_OF_RANGE_COLOR) if self._out_of_range[cell] else None)
        return None

    def _time_problem(self, record: int) -> Optional[str]:
        name = next((n for n, records in self.time_report.problems.items() if record in records), None)
        if name is None or name == "missing":
            return name and "Missing time"
        step = (self._values[record, 0] - self._values[record - 1, 0]) / np.timedelta64(1, "s")
        return f"{name.capitalize()}: {abs(step):.10g} s {'before' if step < 0 else 'after'} the previous record"

    def _problem(self, cell: tuple[int, int]) -> Optional[str]:
        if self.time_report is not None:
            return self._time_problem(cell[0])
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
        return "\n".join("\t".join(self._text(v) for v in row)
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
        self.summary.setTextFormat(Qt.PlainText)
        self.next_button = QPushButton("Next problem")
        self.next_button.setToolTip("Go to the next missing or out-of-range value")
        self.next_button.clicked.connect(self._go_to_next_problem)
        self.view = _CopyingTable(self._copy_selection)
        self.view.horizontalHeader().setResizeContentsPrecision(_MEASURED_ROWS)
        self.go_to = QLineEdit()
        self.go_to.setPlaceholderText("Go to record or time…")
        self.go_to.setToolTip("A record number, a time such as 2020-01-31T12:30, or an hour of the first day: 12:30")
        self.go_to.setClearButtonEnabled(True)
        self.go_to.setMaximumWidth(220)
        self.go_to.returnPressed.connect(self._go_to_record)
        self.notation = QComboBox()
        self.notation.addItems(_NOTATIONS)
        self.notation.setToolTip("How integers are written: flags and status words are easier to read in binary")
        self.notation.currentTextChanged.connect(self._on_notation)
        self.notation.hide()
        bar = QHBoxLayout()
        bar.addWidget(self.summary, 1)
        bar.addWidget(self.notation)
        bar.addWidget(self.go_to)
        bar.addWidget(self.next_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.view)

    def show_model(self, model: ValuesModel) -> None:
        previous = self.view.model()
        model.setParent(self)
        self.notation.setVisible(model.is_integer)
        model.set_notation(self.notation.currentText())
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
        if model.time_report is not None:
            return " · ".join(parts + time_problems(model.time_report))
        parts += [f"{count:,} {what}".replace(",", " ") for count, what in
                  ((model.missing_count, "missing"), (model.out_of_range_count, "out of range")) if count]
        return " · ".join(parts)

    def _on_notation(self, notation: str) -> None:
        model = self.view.model()
        if model is None:
            return
        model.set_notation(notation)
        if model.columnCount() <= _FITTED_COLUMNS:
            self.view.resizeColumnsToContents()

    def _go_to_record(self) -> None:
        model = self.view.model()
        try:
            record = model.record_at(self.go_to.text())
        except ValueError as e:
            self.summary.setText(str(e))
            return
        self.summary.setText(self._summary_of(model))
        column = max(self.view.currentIndex().column(), 0)
        self.view.setCurrentIndex(model.index(record, column))
        self.view.scrollTo(model.index(record, column), QTableView.PositionAtCenter)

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
