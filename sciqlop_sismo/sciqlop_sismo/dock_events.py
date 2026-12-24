"""Events tab — pick an earthquake, then list stations around it.

Same threading model as the Stations tab (`QThreadPool` + `QRunnable`).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from PySide6.QtCore import (
    QObject, QRunnable, Qt, QThreadPool, Signal,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QTableWidget, QVBoxLayout, QWidget,
)

from .channels import add_channels, channel_row, coverage_text
from .dock_stations import (
    _waterfall_supported, open_waterfall, run_station_search, utc_picker, with_note,
)
from .fdsn_client import drop_channels_without_data, search_events, search_stations
from .sortable import SortableTableItem, sorting_paused


class _EventsSignals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class _SearchEventsRunnable(QRunnable):
    def __init__(self, signals: _EventsSignals, **kwargs):
        super().__init__()
        self._signals = signals
        self._kwargs = kwargs

    def run(self):
        try:
            cat = search_events(**self._kwargs)
            self._signals.completed.emit(cat)
        except Exception as exc:  # noqa: BLE001
            self._signals.failed.emit(f"{type(exc).__name__}: {exc}")


class _StationsSignals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class _SearchStationsRunnable(QRunnable):
    def __init__(self, signals: _StationsSignals, only_with_data: bool, **kwargs):
        super().__init__()
        self._signals = signals
        self._only_with_data = only_with_data
        self._kwargs = kwargs

    def run(self):
        try:
            self._signals.completed.emit(run_station_search(
                search_stations, drop_channels_without_data, self._kwargs, self._only_with_data))
        except Exception as exc:  # noqa: BLE001
            self._signals.failed.emit(f"{type(exc).__name__}: {exc}")


class EventsTab(QWidget):
    search_finished = Signal()
    stations_finished = Signal()

    def __init__(self, provider, status_sink: Callable[[str], None], parent=None):
        super().__init__(parent)
        self._provider = provider
        self._status_sink = status_sink
        self._events_signals = _EventsSignals()
        self._events_signals.completed.connect(self._on_events_completed)
        self._events_signals.failed.connect(self._on_events_failed)
        self._stations_signals = _StationsSignals()
        self._stations_signals.completed.connect(self._on_stations_completed)
        self._stations_signals.failed.connect(self._on_stations_failed)
        self._events = []  # cached list of obspy.event.Event from latest search
        # (origin lat/lon, start, stop, routing) behind the stations table; committed only when
        # results land, so a failed search never pairs old stations with a new event.
        self._stations_query = self._pending_stations_query = None

        root = QVBoxLayout(self)
        row = QHBoxLayout()
        now = datetime.now(tz=timezone.utc)
        self.start_picker = utc_picker()
        self.start_picker.setDateTime(_qt_dt(now - timedelta(days=365)))
        self.end_picker = utc_picker()
        self.end_picker.setDateTime(_qt_dt(now))
        self.min_mag_spin = QDoubleSpinBox()
        self.min_mag_spin.setRange(0.0, 10.0)
        self.min_mag_spin.setSingleStep(0.1)
        self.min_mag_spin.setValue(5.5)
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["USGS", "EMSC", "ISC"])
        self.search_button = QPushButton("Search events")
        for label, w in (
            ("Start UTC", self.start_picker), ("End UTC", self.end_picker),
            ("Min mag", self.min_mag_spin), ("Catalog", self.provider_combo),
        ):
            row.addWidget(QLabel(label))
            row.addWidget(w)
        row.addWidget(self.search_button)
        root.addLayout(row)

        self.events_table = QTableWidget(0, 5)
        self.events_table.setHorizontalHeaderLabels(
            ["Origin time (UTC)", "Lat", "Lon", "Depth (km)", "Magnitude"]
        )
        self.events_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.events_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.events_table.setSortingEnabled(True)
        self.events_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.events_table, 1)

        radius_row = QHBoxLayout()
        self.min_radius_spin = QDoubleSpinBox()
        self.min_radius_spin.setRange(0.0, 180.0)
        self.min_radius_spin.setValue(0.0)
        self.max_radius_spin = QDoubleSpinBox()
        self.max_radius_spin.setRange(0.0, 180.0)
        self.max_radius_spin.setValue(30.0)
        self.channel_edit = QLineEdit("HH?,BH?")
        self.routing_combo = QComboBox()
        self.routing_combo.addItems(["iris-federator", "eida-routing", "IRIS", "RESIF", "GEOFON", "IPGP"])
        self.only_with_data_check = QCheckBox("Only with data")
        self.only_with_data_check.setChecked(True)
        self.only_with_data_check.setToolTip(
            "Hide channels whose data centre returns no samples around the event "
            "(installed, but restricted or never archived)")
        self.find_stations_button = QPushButton("Find stations")
        self.add_button = QPushButton("Add to inventory")
        self.add_button.setToolTip("Add the selected stations to the product tree")
        self.plot_waterfall_button = QPushButton("Plot waterfall")
        self.plot_waterfall_button.setToolTip(
            "Selected stations stacked in one plot, nearest first to the event")
        if not _waterfall_supported():
            self.plot_waterfall_button.setEnabled(False)
            self.plot_waterfall_button.setToolTip("Waterfall plots need SciQLop >= 0.13")
        for label, w in (
            ("Min radius°", self.min_radius_spin),
            ("Max radius°", self.max_radius_spin),
            ("Chan filter", self.channel_edit),
            ("Routing", self.routing_combo),
        ):
            radius_row.addWidget(QLabel(label))
            radius_row.addWidget(w)
        radius_row.addWidget(self.only_with_data_check)
        radius_row.addWidget(self.find_stations_button)
        radius_row.addWidget(self.add_button)
        radius_row.addWidget(self.plot_waterfall_button)
        root.addLayout(radius_row)

        self.stations_table = QTableWidget(0, 5)
        self.stations_table.setHorizontalHeaderLabels(
            ["Network", "Station", "Loc.Chan", "Sample rate", "Coverage"]
        )
        self.stations_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stations_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.stations_table.setSortingEnabled(True)
        self.stations_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.stations_table, 1)

        self.search_button.clicked.connect(self._on_search_events)
        self.find_stations_button.clicked.connect(self._on_find_stations)
        self.add_button.clicked.connect(self._on_add)
        self.plot_waterfall_button.clicked.connect(self._on_plot_waterfall)

    def _on_search_events(self):
        self.search_button.setEnabled(False)  # one at a time: a slower, older answer would win
        self._status_sink(f"Searching {self.provider_combo.currentText()} events…")
        QThreadPool.globalInstance().start(_SearchEventsRunnable(
            self._events_signals,
            start_time=self.start_picker.dateTime().toPython().replace(tzinfo=timezone.utc),
            end_time=self.end_picker.dateTime().toPython().replace(tzinfo=timezone.utc),
            min_magnitude=self.min_mag_spin.value(),
            provider=self.provider_combo.currentText(),
        ))

    def _on_events_completed(self, catalog):
        found = list(catalog)
        self._events = [event for event in found if preferred_origin(event) is not None]
        with sorting_paused(self.events_table):
            self.events_table.setRowCount(len(self._events))
            for row, event in enumerate(self._events):
                self._fill_event_row(row, event)
        unlocated = len(found) - len(self._events)
        self._status_sink(with_note(f"Found {len(self._events)} event(s)",
                                    f"{unlocated} without a location left out" if unlocated else ""))
        self._finish_events_search()

    def _finish_events_search(self):
        self.search_button.setEnabled(True)
        self.search_finished.emit()

    def _fill_event_row(self, row: int, event) -> None:
        origin = preferred_origin(event)
        magnitude = preferred_magnitude(event)
        depth_km = None if origin.depth is None else origin.depth / 1000.0
        t = origin.time.datetime
        cells = (
            SortableTableItem(t.isoformat()),
            SortableTableItem(f"{origin.latitude:.3f}", float(origin.latitude)),
            SortableTableItem(f"{origin.longitude:.3f}", float(origin.longitude)),
            _number_item(depth_km),
            _number_item(magnitude),
        )
        cells[0].setData(Qt.ItemDataRole.UserRole, row)  # index into self._events
        for col, cell in enumerate(cells):
            self.events_table.setItem(row, col, cell)

    def _selected_event(self):
        """The selected event — looked up by the index its row carries, since a
        sorted table's row number no longer matches `self._events`."""
        item = self.events_table.item(self.events_table.currentRow(), 0)
        return None if item is None else self._events[item.data(Qt.ItemDataRole.UserRole)]

    def _on_events_failed(self, message: str):
        self._status_sink(f"Event search failed: {message}")
        self._finish_events_search()

    def selected_origin(self) -> Optional[tuple[float, float]]:
        """(latitude, longitude) of the selected event, or None."""
        event = self._selected_event()
        if event is None:
            return None
        origin = preferred_origin(event)
        return float(origin.latitude), float(origin.longitude)

    def _on_find_stations(self):
        event = self._selected_event()
        if event is None:
            self._status_sink("No event selected")
            return
        origin = preferred_origin(event)
        t0 = origin.time.datetime
        if t0.tzinfo is None:
            t0 = t0.replace(tzinfo=timezone.utc)
        t_start = t0 - timedelta(minutes=5)
        t_end = t0 + timedelta(minutes=25)
        routing = self.routing_combo.currentText()
        self._pending_stations_query = ((origin.latitude, origin.longitude), t_start, t_end, routing)
        self.find_stations_button.setEnabled(False)
        self._status_sink("Searching stations around event…")
        QThreadPool.globalInstance().start(_SearchStationsRunnable(
            self._stations_signals, self.only_with_data_check.isChecked(),
            network="*", station="*", location="*",
            channel=self.channel_edit.text(),
            start_time=t_start, end_time=t_end,
            routing=routing,
            latitude=origin.latitude, longitude=origin.longitude,
            min_radius_deg=self.min_radius_spin.value(),
            max_radius_deg=self.max_radius_spin.value(),
        ))

    def _on_stations_completed(self, result):
        inv, note = result
        self._stations_query = self._pending_stations_query
        rows = [channel_row(net, sta, chan) for net in inv.networks for sta in net.stations
                for chan in sta.channels]
        with sorting_paused(self.stations_table):
            self.stations_table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                self._fill_station_row(r, row)
        self._status_sink(with_note(f"Found {len(rows)} channel(s) near event", note))
        self._finish_stations_search()

    def _finish_stations_search(self):
        self.find_stations_button.setEnabled(True)
        self.stations_finished.emit()

    def _fill_station_row(self, r: int, row: dict) -> None:
        cells = (
            SortableTableItem(row["network"]),
            SortableTableItem(row["station"]),
            SortableTableItem(f"{row['location']}.{row['channel']}"),
            SortableTableItem(f"{row['sample_rate']:.2f} Hz", row["sample_rate"]),
            SortableTableItem(coverage_text(row)),
        )
        cells[0].setData(Qt.ItemDataRole.UserRole, row)
        for col, cell in enumerate(cells):
            self.stations_table.setItem(r, col, cell)

    def _on_stations_failed(self, message: str):
        self._status_sink(f"Station search failed: {message}")
        self._finish_stations_search()

    def _selected_station_rows(self) -> list[dict]:
        return [self.stations_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in self.stations_table.selectionModel().selectedRows()]

    def _on_plot_waterfall(self):
        rows = self._selected_station_rows()
        if not rows or self._stations_query is None:
            self._status_sink("No station rows selected")
            return
        origin, start, stop, routing = self._stations_query
        add_channels(self._provider, rows, routing)
        open_waterfall(self._provider, rows, origin, start, stop, status_sink=self._status_sink)

    def _on_add(self):
        rows = self._selected_station_rows()
        if not rows:
            self._status_sink("No station rows selected")
            return
        add_channels(self._provider, rows, routing=self._stations_query[-1])
        self._status_sink(f"Added {len(rows)} channel(s) to inventory")


def preferred_origin(event):
    """Some catalogues name no preferred origin. None when the event has no usable one."""
    origin = event.preferred_origin() or next(iter(event.origins), None)
    if origin is None or None in (origin.time, origin.latitude, origin.longitude):
        return None
    return origin


def preferred_magnitude(event) -> Optional[float]:
    magnitude = event.preferred_magnitude() or next(iter(event.magnitudes), None)
    return None if magnitude is None else magnitude.mag


def _number_item(value: Optional[float]) -> SortableTableItem:
    """An unknown value sorts below every known one."""
    if value is None:
        return SortableTableItem("—", float("-inf"))
    return SortableTableItem(f"{value:.1f}", float(value))


def _qt_dt(dt: datetime):
    from PySide6.QtCore import QDateTime
    return QDateTime.fromString(dt.strftime("%Y-%m-%dT%H:%M:%S"), "yyyy-MM-ddTHH:mm:ss")
