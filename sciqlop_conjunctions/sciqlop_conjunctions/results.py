"""What a search found: the events, why each was found, and saving them."""
from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone
from textwrap import wrap
from typing import Iterable, Mapping, Optional

import numpy as np
from pydantic import ValidationError
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from . import catalog, plot_panels
from .background import Task
from .examples import Example
from .footpoints import feet
from .map import MapView
from .model import Condition, Event, Search, SearchResult
from .places import places, wind
from .presentation import (Cell, Column, about, as_text, as_tooltip, columns, default_name, explain, field_lines, limit_title, moments,
                           notes, picks, rows, search_text, separations, summary)
from .timeline import Timeline
from .widgets import link_button, menu_button

log = logging.getLogger(__name__)

_SORT_KEY = Qt.UserRole + 1
_CURVES = [QColor(c) for c in ("#3b82f6", "#16a34a", "#ca8a04", "#9333ea", "#0891b2", "#c026d3", "#65a30d")]
_LIMIT, _EVENT, _SELECTED = QColor("#dc2626"), QColor(59, 130, 246, 22), QColor(59, 130, 246, 70)
_WARNING = QColor("#ef4444")
_UNTICKED = "QTableView::indicator:unchecked { width: 12px; height: 12px; border: 1px solid palette(text); border-radius: 3px; }"
_MOST_MARKED = 200  # simplify: beyond, no event is marked; one drawn item each would slow the plot down
_TITLE_WIDTH = 13
_AROUND_TITLE = 40  # px, for the margins and the arrow of the sorted column
_HOUR = 3600.0
_MOST_SIDE_BY_SIDE = 4
_PLOT_HEIGHT = 170  # below that, the axis labels leave no room for the curve


def curve_colors(result: SearchResult) -> dict[str, QColor]:
    return {partner: _CURVES[i % len(_CURVES)] for i, partner in enumerate(result.curves)}


def wind_was_looked_up(result: SearchResult) -> bool:
    return any(name.endswith("_measured_fraction") for event in result.events for name in event.attributes)


class _Item(QTableWidgetItem):
    """Sorts on its value, not on its text."""

    def __init__(self, cell: Cell):
        super().__init__(f"⚠ {cell.text}" if cell.warning else cell.text)
        self.setData(_SORT_KEY, cell.key)
        self.setToolTip(as_tooltip(f"{cell.text}: {cell.warning.lower()}" if cell.warning else cell.text))
        if cell.warning:
            self.setForeground(_WARNING)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        return self.data(_SORT_KEY) < other.data(_SORT_KEY)


class EventTable(QTableWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAccessibleName("Events found")
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setStyleSheet(_UNTICKED)  # SciQLop's dark theme draws it almost invisible
        self.verticalHeader().hide()
        self.horizontalHeader().setStretchLastSection(True)

    @staticmethod
    def _on_several_lines(title: str, cells: list[Cell]) -> str:
        """As many characters on a line as the longest cell."""
        return "\n".join(wrap(title, max([_TITLE_WIDTH, *(len(cell.text) for cell in cells)])))

    def show_events(self, columns: list[Column], cells: list[list[Cell]]) -> None:
        self.setSortingEnabled(False)  # sorting while filling would scatter a row's cells
        self.clear()
        self.columns_shown = columns
        self.setColumnCount(len(columns))
        self.setHorizontalHeaderLabels([self._on_several_lines(column.title, [row[c] for row in cells]) for c, column in enumerate(columns)])
        for c, column in enumerate(columns):
            self.horizontalHeaderItem(c).setToolTip(as_tooltip(column.explained) if column.explained else "")
        self.setRowCount(len(cells))
        for r, row in enumerate(cells):
            for c, cell in enumerate(row):
                self.setItem(r, c, _Item(cell))
            self.item(r, 0).setData(Qt.UserRole, r)
            self.item(r, 0).setCheckState(Qt.Checked)
        self.sortByColumn(0, Qt.AscendingOrder)
        self.setSortingEnabled(True)
        self._fit_columns()

    def _fit_columns(self) -> None:
        """Qt's own fit leaves room for a sort arrow as tall as the header, 60 pixels too many with 3 lines."""
        text_width = self.horizontalHeader().fontMetrics().horizontalAdvance
        for c in range(self.columnCount()):
            title = max(map(text_width, self.horizontalHeaderItem(c).text().split("\n")))
            self.setColumnWidth(c, max(title + _AROUND_TITLE, self.sizeHintForColumn(c)))

    def event_index(self) -> Optional[int]:
        """Which event is selected, whatever the order shown."""
        chosen = self.selectedItems()
        return self.item(chosen[0].row(), 0).data(Qt.UserRole) if chosen else None

    def select_event(self, index: int) -> None:
        self.selectRow(next(r for r in range(self.rowCount()) if self.item(r, 0).data(Qt.UserRole) == index))

    def ticked(self) -> list[int]:
        """Which events are ticked, whatever the order shown."""
        firsts = (self.item(r, 0) for r in range(self.rowCount()))
        return sorted(first.data(Qt.UserRole) for first in firsts if first.checkState() == Qt.Checked)

    def tick(self, wanted: Iterable[int]) -> None:
        """These events and no other."""
        wanted = set(wanted)
        self.blockSignals(True)
        for r in range(self.rowCount()):
            first = self.item(r, 0)
            first.setCheckState(Qt.Checked if first.data(Qt.UserRole) in wanted else Qt.Unchecked)
        self.blockSignals(False)
        self.viewport().update()


class _Plot(QWidget):
    """One condition's number against time for every partner, with its limit."""

    def __init__(self, condition: Condition, limit, curves: Mapping[str, tuple[np.ndarray, np.ndarray]],
                 events: tuple[Event, ...]):
        from SciQLopPlots import SciQLopTimeSeriesPlot
        super().__init__()
        self._times = next(iter(curves.values()))[0]
        self._numbers = {partner: numbers for partner, (_, numbers) in curves.items()}
        self._bounds = [b for b in (limit.min, limit.max) if b is not None]
        self.plot = SciQLopTimeSeriesPlot()
        self.plot.setMinimumHeight(_PLOT_HEIGHT)
        self.plot.y_axis().set_label(f"{condition.quantity} ({condition.unit})" if condition.unit else condition.quantity)
        for i, (partner, numbers) in enumerate(self._numbers.items()):
            self.plot.line(self._times, numbers, [partner], [_CURVES[i % len(_CURVES)]])
        self.plot.legend().set_visible(len(self._numbers) > 1)  # it would hide the curve to say nothing new
        self.plot.legend().set_columns(min(len(self._numbers), _MOST_SIDE_BY_SIDE))
        self._limits = [self.plot.horizontal_line(b, color=_LIMIT) for b in self._bounds]
        self.spans = [self._span(event) for event in events] if len(events) <= _MOST_MARKED else []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(limit_title(condition, limit)))
        layout.addWidget(self.plot, 1)

    def _span(self, event: Event):
        from SciQLopPlots import SciQLopPlotRange
        span = SciQLopPlotRange(event.start.timestamp(), event.stop.timestamp())
        return self.plot.vertical_span(span, color=_EVENT, read_only=True)

    def _show_range(self, start: float, stop: float, partners: Iterable[str]) -> None:
        from SciQLopPlots import SciQLopPlotRange
        self.plot.x_axis().set_range(SciQLopPlotRange(start, stop))
        shown = (self._times >= start) & (self._times <= stop)
        seen = np.concatenate([self._numbers[p][shown] for p in partners])
        reach = np.concatenate((seen[np.isfinite(seen)], self._bounds))
        margin = 0.05 * float(np.ptp(reach)) or 1.0
        self.plot.y_axis().set_range(SciQLopPlotRange(float(reach.min()) - margin, float(reach.max()) + margin))
        self.plot.replot()

    def show_everything(self) -> None:
        self._show_range(float(self._times[0]), float(self._times[-1]), self._numbers)

    def show_event(self, index: int, event: Event) -> None:
        for i, span in enumerate(self.spans):
            span.set_color(_SELECTED if i == index else _EVENT)
        start, stop = event.start.timestamp(), event.stop.timestamp()
        around = max(stop - start, _HOUR)
        self._show_range(start - around, stop + around, event.partners)

    def follow_theme(self, palette: QPalette) -> None:
        from SciQLopPlots import SciQLopTheme
        dark = palette.color(QPalette.Window).lightnessF() < 0.5
        theme = SciQLopTheme.dark() if dark else SciQLopTheme.light()  # no parent: the plot takes ownership
        theme.set_background(palette.color(QPalette.Base))
        theme.set_foreground(palette.color(QPalette.Text))
        self.plot.set_theme(theme)


class CurvesView(QScrollArea):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._shown: list[_Plot] = []
        content = QWidget()
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.setWidget(content)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)

    @property
    def plots(self) -> list:
        return [shown.plot for shown in self._shown]

    @property
    def marked(self) -> list[list]:
        """The marks of the events, for each plot."""
        return [shown.spans for shown in self._shown]

    def show_result(self, result: SearchResult, conditions: Mapping[str, Condition]) -> None:
        for old in self._shown:
            self._layout.removeWidget(old)
            old.hide()
            old.deleteLater()
        self._shown = [_Plot(conditions[use.id], use.limit or conditions[use.id].default_limit,
                             {partner: curves[use.id] for partner, curves in result.curves.items()}, result.events)
                       for use in result.search.conditions]
        for new in self._shown:
            self._layout.addWidget(new)
            new.show_everything()
        self._follow_theme()

    def show_everything(self) -> None:
        for shown in self._shown:
            shown.show_everything()

    def show_event(self, index: int, event: Event) -> None:
        for shown in self._shown:
            shown.show_event(index, event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            self._follow_theme()

    def _follow_theme(self) -> None:
        for shown in self._shown:
            shown.follow_theme(self.palette())


class SaveBar(QWidget):
    saved = Signal(str)
    """The path of the catalog."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._result: Optional[SearchResult] = None
        self._opened: Optional[str] = None  # the catalog these events come from
        self._asked: Optional[SearchResult] = None  # the one "replace?" is about, whatever the name became since
        self._saving = False
        self.name = QLineEdit()
        self.name.setAccessibleName("Catalog name")
        self.name.textEdited.connect(lambda: self._say(""))
        self.name.returnPressed.connect(self._save_named)
        self.save = QPushButton("Save as catalog")
        self.save.clicked.connect(self._save_named)
        self.copy = QPushButton("Copy the table")
        self.copy.setToolTip("Copies the ticked events, to paste in a spreadsheet")
        self.message = QLabel(textFormat=Qt.PlainText)
        self.message.setWordWrap(True)
        self.replace = QPushButton("Replace its events")
        self.replace.clicked.connect(lambda: self._save(self._asked, replace=True))
        self.keep = QPushButton("Keep it")
        self.keep.clicked.connect(lambda: self._say(""))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widgets in ((QLabel("Catalog"), self.name, self.save, self.copy), (self.message, self.replace, self.keep)):
            row = QHBoxLayout()
            for widget in widgets:
                row.addWidget(widget, 1 if widget in (self.name, self.message) else 0)
            layout.addLayout(row)
        self._say("")

    def offer(self, result: SearchResult, name: str, opened: Optional[str] = None) -> None:
        self._result, self._opened = result, opened
        self.name.setText(name)
        self._say("")

    def keep_only(self, result: SearchResult, count: int) -> None:
        """What to save instead, out of `count` events."""
        self.complete(result)
        kept = len(result.events)
        self.save.setText("Save as catalog" if kept == count else f"Save {kept} of {count} events")
        self._say("")

    def complete(self, result: SearchResult) -> None:
        """The same events, that are better known."""
        self._result = result

    def _say(self, text: str, ask: bool = False) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))
        self.replace.setVisible(ask)
        self.keep.setVisible(ask)

    def _save_named(self) -> None:
        if not self._result.events:
            self._say("Tick at least one event to save.")
            return
        try:
            result = self._result.renamed(self.name.text().strip())
        except ValidationError as e:
            self._say(explain(e, Search))
            return
        self._save(result, replace=False)

    def _show_saving(self, saving: bool) -> None:
        self._saving = saving
        self.save.setEnabled(not saving)
        self.name.setReadOnly(saving)

    def _path(self, name: str) -> Optional[str]:
        """Back where it was opened from, unless it has another name: that one may not be mine to change."""
        return self._opened if self._opened and self._opened.rsplit("//", 1)[-1] == name else None

    def _save(self, result: SearchResult, replace: bool) -> None:
        if self._saving:
            return
        self._asked = result
        self._show_saving(True)
        self._say("Saving…")
        # in a thread, because saving waits there for a catalog that is still loading
        task = Task(self).start(catalog.save_result, result, self._path(result.search.name), replace=replace)
        task.succeeded.connect(self._on_saved)
        task.failed.connect(self._on_not_saved)

    def _on_saved(self, path: str) -> None:
        self._show_saving(False)
        self._say(f"Saved in {path.replace('//', ' › ')}")
        self.saved.emit(path)

    def _on_not_saved(self, error: Exception) -> None:
        self._show_saving(False)
        if isinstance(error, FileExistsError):
            self._say(f"There is already a catalog named “{self._asked.search.name}”.", ask=True)
        else:
            self._say(f"Not saved: {error}")


class ResultsView(QWidget):
    tried = Signal(object)
    """An example, when it is clicked."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.result: Optional[SearchResult] = None
        self._conditions: Mapping[str, Condition] = {}
        self._shown: tuple[list[Column], list[list[Cell]]] = [], []
        self.title = QLabel("Choose spacecraft and conditions, then find when they hold.", textFormat=Qt.PlainText)
        self.title.setWordWrap(True)
        self._offered = QWidget()
        QVBoxLayout(self._offered).setContentsMargins(0, 0, 0, 0)
        self._offered.layout().addWidget(QLabel("Or try an example:"))
        self._offered.hide()
        self.examples: list[QPushButton] = []
        self.notice = QLabel(textFormat=Qt.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._notes: tuple[list[str], list[str]] = [], []
        self.notes = link_button("")
        self.notes.setCheckable(True)
        self.notes.setToolTip("Dates without an orbit or a measurement, and other limits of this search")
        self.notes.toggled.connect(self._show_notes)
        self.table = EventTable()
        self.table.itemSelectionChanged.connect(self._show_selected)
        self.table.itemChanged.connect(self._follow_ticks)
        self.table.clicked.connect(self._show_selected)  # also when it is selected already, to come back to it
        self.plot_data = QPushButton("Plot the data")
        self.plot_data.setToolTip("Magnetic field, speed and density of the solar wind at each spacecraft, in a new plot panel. "
                                  "A partner that sees the event later or earlier is shifted to the time of the reference. "
                                  "Vectors are blue (R or X), orange (T or Y) and green (N or Z), and their length is grey")
        self.plot_data.clicked.connect(self._plot_data)
        self.look_up_wind = QPushButton("Look up the wind")
        self.look_up_wind.setToolTip("Adds the solar wind speed measured at each spacecraft, and the events it agrees with")
        self.show_in_plot = menu_button("Show in a plot panel", self._fill_plot_menu)
        self.show_in_plot.setToolTip("Sets the time range of a plot panel to the selected event")
        self.whole = QPushButton("Whole period")
        self.whole.setToolTip("Shows the curves over the whole search; click an event to come back to it")
        self.tick = menu_button("Tick", self._fill_ticks_menu)
        self.tick.setToolTip("Ticks all the events, or a part of them, by partner or by how sure they are. Only ticked events are saved and copied")
        self.view = menu_button("View")
        self.view.menu().setToolTipsVisible(True)
        self.about = QLabel(textFormat=Qt.PlainText)
        self.about.setWordWrap(True)
        self.about.setAccessibleName("About the selected event")
        self.about.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.timeline = Timeline()
        self.timeline.chosen.connect(self.table.select_event)
        self.show_timeline = self._part("Timeline")
        self.show_timeline.setToolTip("Shows every event over the whole period, a row per partner; click one to select it")
        self.show_timeline.toggled.connect(self._show_or_hide_timeline)
        self.curves = CurvesView()
        self.map = MapView()
        self.show_map = self._part("Map")
        self.show_map.setToolTip("Shows where the spacecraft of the selected event are, around the Sun")
        self.show_map.toggled.connect(self._show_or_hide_map)
        self.whole.clicked.connect(self.curves.show_everything)
        self.save_bar = SaveBar()
        self.save_bar.copy.clicked.connect(self._copy)
        self._split = QSplitter(Qt.Vertical)
        self._split.addWidget(self.table)
        why = QSplitter()
        why.addWidget(self.curves)
        why.addWidget(self.map)
        why.setStretchFactor(0, 1)
        why.setChildrenCollapsible(False)
        below = QWidget()
        why_and_notes = QVBoxLayout(below)
        why_and_notes.setContentsMargins(0, 0, 0, 0)
        why_and_notes.addWidget(self.about)
        why_and_notes.addLayout(self._row(self.plot_data, self.show_in_plot, None, self.whole))
        why_and_notes.addWidget(why, 1)
        self._split.addWidget(below)
        self._split.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        self._actions = QWidget()
        self._actions.setLayout(self._row(self.tick, self.look_up_wind, None, self.notes, self.view))
        for widget in (self.title, self._offered, self.notice, self._actions, self.timeline, self._split, self.save_bar):
            layout.addWidget(widget, 1 if widget is self._split else 0)
        layout.addStretch(0)  # keeps the title and the examples together at the top
        for widget in (self.notice, self._actions, self.timeline, self._split, self.save_bar):
            widget.hide()

    def _part(self, name: str) -> QAction:
        """That can be hidden, from the menu."""
        action = self.view.menu().addAction(name)
        action.setCheckable(True)
        action.setChecked(True)
        return action

    @staticmethod
    def _row(*widgets: Optional[QWidget]) -> QHBoxLayout:
        """None pushes the next ones to the right."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        for widget in widgets:
            row.addStretch(1) if widget is None else row.addWidget(widget)
        return row

    def offer(self, examples: list[Example]) -> None:
        """Until something is found."""
        if self.result is not None or self.examples:
            return
        for example in examples:
            button = QPushButton(example.text)
            button.clicked.connect(lambda _=False, chosen=example: self.tried.emit(chosen))
            self._offered.layout().addWidget(button, 0, Qt.AlignLeft)
            self.examples.append(button)
        self._offered.show()

    def show_result(self, result: SearchResult, conditions: Mapping[str, Condition], opened: Optional[str] = None) -> None:
        """What a search found, or what is in the catalog `opened`."""
        self._conditions = conditions
        self._offered.hide()
        self.title.setText(f"{summary(result)} - {search_text(result.search, conditions)}")
        self._fill(result)
        self.table.setVisible(bool(result.events))
        self.curves.show_result(result, conditions)
        self.timeline.show_events(result.events, result.search.start, result.search.stop, curve_colors(result))
        self._split.show()
        self._show_or_hide_map()
        self._show_or_hide_timeline()
        self.save_bar.setVisible(bool(result.events))
        self._actions.setVisible(bool(result.events))
        self.offer_wind()
        if result.events:
            self.save_bar.offer(result, opened.rsplit("//", 1)[-1] if opened else default_name(result.search, conditions), opened)
            self._follow_ticks()
            self.table.selectRow(0)
            self._show_selected()

    def _fill(self, result: SearchResult) -> None:
        self.result = result
        self._notes = notes(result, self._conditions)
        self._show_notes()
        self.table.blockSignals(True)
        self._shown = columns(result, self._conditions), rows(result, self._conditions)
        self.table.show_events(*self._shown)
        self.table.blockSignals(False)

    def _show_notes(self, *_) -> None:
        """A single one takes no more room than the button."""
        vital, others = self._notes
        few = len(others) < 2
        self.notes.setVisible(not few)
        self.notes.setText(f"{'Hide ' if self.notes.isChecked() else ''}{len(others)} notes")
        shown = "\n".join([*vital, *(others if few or self.notes.isChecked() else [])])
        self.notice.setText(shown)
        self.notice.setVisible(bool(shown))

    def complete(self, result: SearchResult) -> None:
        """The same events, that are better known: what the user did with them meanwhile is kept."""
        ticked, selected, header = self.table.ticked(), self.table.event_index(), self.table.horizontalHeader()
        sorted_by, order = self._shown[0][header.sortIndicatorSection()].title, header.sortIndicatorOrder()
        self._fill(result)
        self.table.sortByColumn([c.title for c in self._shown[0]].index(sorted_by), order)
        self.table.tick(ticked)
        self.save_bar.complete(replace(result, events=tuple(result.events[i] for i in ticked)))
        if selected is not None:
            self.table.blockSignals(True)  # the curves stay where they were moved to
            self.table.select_event(selected)
            self.table.blockSignals(False)
            self._describe(result.events[selected])
        self.offer_wind()

    def offer_wind(self) -> None:
        """Unless it is known already, or the events are still to come."""
        result = self.result
        self.look_up_wind.setVisible(result is not None and not wind_was_looked_up(result)
                                     and any(event.start < datetime.now(timezone.utc) for event in result.events))

    def selected(self) -> Optional[Event]:
        index = self.table.event_index()
        return None if index is None else self.result.events[index]

    def _show_selected(self) -> None:
        event = self.selected()
        if event is not None:
            self.curves.show_event(self.table.event_index(), event)
            self.timeline.select(self.table.event_index())
            self._describe(event)

    def _describe(self, event: Event) -> None:
        search = self.result.search
        self.about.setText(self._told(event))
        self.map.show_places(places(search, event), wind(search, event), curve_colors(self.result))

    def _told(self, event: Event) -> str:
        search = self.result.search
        where = " ".join(filter(None, (about(event), separations(places(search, event)))))
        return "\n".join(filter(None, (where, field_lines(list(feet(search, event).values())))))

    def _plot_data(self) -> None:
        event = self.selected()
        if event is None:
            return
        self.about.setText(f"{self._told(event)}\n{self._plotted(event)}".strip())

    def _plotted(self, event: Event) -> str:
        """Plots the data of an event, and tells what could not be."""
        if event.start > datetime.now(timezone.utc):
            return "This event is still to come: there is no data yet."
        name = f"{self.result.search.reference} - {', '.join(event.partners)} {event.start:%Y-%m-%d}"
        try:
            missing = plot_panels.show_data(name, places(self.result.search, event), event.start, event.stop)
        except Exception as e:
            log.exception("could not plot the data")
            return f"Could not plot the data: {e}"
        return f"Not known at that time: {'; '.join(missing)}." if missing else ""

    def _tick(self, wanted: Iterable[int]) -> None:
        self.table.tick(wanted)
        self._follow_ticks()

    def _fill_ticks_menu(self) -> None:
        menu, everything = self.tick.menu(), tuple(range(len(self.result.events)))
        menu.clear()
        menu.addAction(f"All ({len(everything)})").triggered.connect(lambda: self._tick(everything))
        menu.addAction("None").triggered.connect(lambda: self._tick(()))
        menu.addSeparator()
        for text, those in picks(self.result.events):
            menu.addAction(f"{text} ({len(those)})").triggered.connect(lambda _=False, those=those: self._tick(those))

    def _follow_ticks(self) -> None:
        events = self.result.events
        self.timeline.tick(self.table.ticked())
        ticked = [events[i] for i in self.table.ticked()]
        self.save_bar.keep_only(replace(self.result, events=tuple(ticked)), len(events))

    def _show_or_hide_map(self) -> None:
        self.map.setVisible(self.show_map.isChecked() and self.result is not None and bool(self.result.events))

    def _show_or_hide_timeline(self) -> None:
        several = self.result is not None and len(self.result.events) > 1
        self.show_timeline.setVisible(several)
        self.timeline.setVisible(several and self.show_timeline.isChecked())

    def _copy(self) -> None:
        shown, cells = self._shown
        QGuiApplication.clipboard().setText(as_text([c.full_title for c in shown], [cells[i] for i in self.table.ticked()]))

    def _fill_plot_menu(self) -> None:
        menu, event = self.show_in_plot.menu(), self.selected()
        menu.clear()
        for moment in moments(self.result.search, event) if event is not None else ():
            menu.addSection(f"When {moment.body} sees it")
            for name in (*plot_panels.names(), None):
                action = menu.addAction(f"{name or 'New panel'}, at the time of {moment.body}")
                action.triggered.connect(lambda _=False, n=name, m=moment: plot_panels.show(n, m.start, m.stop))
