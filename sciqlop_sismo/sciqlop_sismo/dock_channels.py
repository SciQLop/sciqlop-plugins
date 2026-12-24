"""My channels tab — what is in the inventory: plot it again, or remove it."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QVBoxLayout, QWidget,
)

from .dock_stations import plot_channels
from .sortable import SortableTableItem, sorting_paused
from .worker import physical_units

COLUMNS = ("Network", "Station", "Loc.Chan", "Sample rate", "Units", "Source")


class ChannelsTab(QWidget):
    def __init__(self, provider, status_sink: Callable[[str], None],
                 window: Callable[[], tuple], parent=None):
        """`window`: the (start, stop) shown when plotting archive channels."""
        super().__init__(parent)
        self._provider, self._status_sink, self._window = provider, status_sink, window

        self.empty_label = QLabel(
            "No channel yet. Find some in the Stations or Events tab and add them to the "
            "inventory, or open a local file.")
        self.empty_label.setWordWrap(True)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        self.plot_waveform_button = QPushButton("Plot waveform")
        self.plot_spectrogram_button = QPushButton("Plot spectrogram")
        for button in (self.plot_waveform_button, self.plot_spectrogram_button):
            button.setToolTip("Over the time range set in the Stations tab; local files over their own")
        self.remove_button = QPushButton("Remove from inventory")
        self.remove_button.setToolTip("Local files stay on the disk")
        self._buttons = (self.plot_waveform_button, self.plot_spectrogram_button, self.remove_button)

        root = QVBoxLayout(self)
        root.addWidget(self.empty_label)
        root.addWidget(self.table, 1)
        row = QHBoxLayout()
        for button in self._buttons:
            row.addWidget(button)
        row.addStretch(1)
        root.addLayout(row)

        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.plot_waveform_button.clicked.connect(lambda: self._plot("waveform"))
        self.plot_spectrogram_button.clicked.connect(lambda: self._plot("spectrogram"))
        self.remove_button.clicked.connect(self._remove)
        self._update_buttons()

    def refresh(self) -> None:
        records = list(self._provider.channels())
        with sorting_paused(self.table):
            self.table.setRowCount(len(records))
            for row, record in enumerate(records):
                self._fill_row(row, record)
        self.empty_label.setVisible(not records)
        self._update_buttons()

    def _fill_row(self, row: int, record: dict) -> None:
        rate = float(record["sampling_rate_hz"])
        cells = (
            SortableTableItem(record["network"]),
            SortableTableItem(record["station"]),
            SortableTableItem(f"{record['location']}.{record['channel']}"),
            SortableTableItem(f"{rate:.2f} Hz", rate),
            SortableTableItem(physical_units(record.get("sensitivity"), record.get("input_units"))),
            SortableTableItem("local file" if _is_local(record) else record["routing"]),
        )
        cells[0].setData(Qt.ItemDataRole.UserRole, record)
        if _is_local(record):
            cells[-1].setToolTip(str(record.get("path")))
        for column, cell in enumerate(cells):
            self.table.setItem(row, column, cell)

    def _selected(self) -> list[dict]:
        return [self.table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in self.table.selectionModel().selectedRows()]

    def _update_buttons(self) -> None:
        for button in self._buttons:
            button.setEnabled(bool(self._selected()))

    def _plot(self, kind: str) -> None:
        records = self._selected()
        start, stop = file_window(records) or self._window()
        plot_channels(records, kind, start, stop, status_sink=self._status_sink)

    def _remove(self) -> None:
        records = self._selected()
        self._provider.remove_channels(
            [(r["network"], r["station"], r["location"], r["channel"]) for r in records])
        self.refresh()
        self._status_sink(f"Removed {len(records)} channel(s) from the inventory")


def _is_local(record: dict) -> bool:
    return record["routing"].startswith("local:")


def file_window(records: list[dict]):
    """(start, stop) covering local files, or None when some channel is not one."""
    if not all(_is_local(r) and "start_date" in r for r in records):
        return None
    dates = [[datetime.fromisoformat(r[key]) for r in records] for key in ("start_date", "stop_date")]
    return min(dates[0]), max(dates[1])
