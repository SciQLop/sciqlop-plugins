"""Dock showing, record by record, the spectrum a moment fit used and every model it tried."""
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QObject, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSlider, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from .fit_plots import QUANTITIES, FitPlots
from .flybys import flybys
from .moments_errors import MOMENTS
from .moments_export import write_moments
from .moments_fit import FLOOR_CHOICES, MODEL_CHOICES, SPECIES_LABELS, SPECIES_MASS_TABLE
from .moments_inspect import MODEL_LABELS, RecordView, day_ranges, inspectable_records, load_day, moment_text, \
    nearest_record, populations_text, record_view

_TABLE_COLUMNS = ("Model", "χ²", "n (cm⁻³)", "T core (eV)", "T hot (eV)", "Populations", "Verdict")


_ROWS_SHOWN = 2  # what the automatic choice tries


def _method_doc() -> QTextBrowser:
    doc = QTextBrowser()
    doc.setOpenExternalLinks(True)
    doc.setMarkdown((Path(__file__).parent / "moments_method.md").read_text(encoding="utf-8"))
    return doc


def _combo(choices: dict, tip: str) -> QComboBox:
    combo = QComboBox()
    for label, value in choices.items():
        combo.addItem(label, value)
    combo.setToolTip(tip)
    return combo


def _utc(time: float) -> datetime:
    return datetime.fromtimestamp(time, tz=timezone.utc)


def _flyby_days() -> dict:
    """Every day with data, the last flyby first."""
    days = {}
    for flyby in reversed(flybys()):
        first, last = _utc(flyby.start).date(), _utc(flyby.stop).date()
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            days[f"{flyby.name}: {day}"] = day
    return days


def _step_button(arrow, tip: str) -> QToolButton:
    button = QToolButton()
    button.setArrowType(arrow)
    button.setToolTip(tip)
    button.setAutoRepeat(True)
    return button


def _verdict(view: RecordView, index: int) -> str:
    if index > 0:
        return ""
    if view.accepted:
        return "Accepted"
    if not view.candidates[0].above_background:
        return "Rejected, a background alone does as well"
    return f"Rejected, χ² is above {view.chi2_max:g}"


def _table_rows(view: RecordView) -> list:
    return [(MODEL_LABELS[c.model], f"{c.chi2:.3g}", *(moment_text(getattr(c, m), c.errors[m]) for m in MOMENTS),
             populations_text(c), _verdict(view, i)) for i, c in enumerate(view.candidates)]


class _DayLoader(QObject):
    loaded = Signal(object)

    def load(self, request: tuple) -> None:
        # The first fit of a day runs every record through up to three curve_fits: keep it off the GUI thread.
        threading.Thread(target=self._run, args=(request,), daemon=True).start()

    def _run(self, request: tuple) -> None:
        result = (request, load_day(*request))
        try:
            self.loaded.emit(result)
        except RuntimeError:  # the inspector was closed meanwhile
            pass


class FitInspector(QWidget):
    record_shown = Signal(float)  # its time

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MSA Fit Inspector")
        self.loading = False
        self._day_data = None
        self._day_request = None  # what _day_data answers
        self._records = []
        self._goal_time = None  # where to stay when another day, species or model is loaded
        self._loader = _DayLoader(self)
        self._loader.loaded.connect(self._on_day_loaded)
        self._create_widgets()
        self._lay_out()
        self._connect()

    def _create_widgets(self) -> None:
        self.species = _combo({SPECIES_LABELS[s]: s for s in SPECIES_MASS_TABLE}, "Which ions")
        self.day = _combo(_flyby_days(), "Days with MSA data")
        self.day.setCurrentIndex(self._index_of_day(flybys()[-1].closest_approach))
        self.model = _combo(MODEL_CHOICES, "Which models to try. The Method tab describes them")
        self.floor = _combo(FLOOR_CHOICES, "Which points a fit may use. The Method tab says what it changes")
        self.quantity = _combo(QUANTITIES, "What the main plot shows. The fit is the same")
        self.previous_button = _step_button(Qt.LeftArrow, "Previous record")
        self.next_button = _step_button(Qt.RightArrow, "Next record")
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setToolTip("Move through the day. The arrow keys work too")
        self.fitted_only = QCheckBox("Only records with a fit")
        self.fitted_only.setChecked(True)
        self.export_button = QPushButton("Export day…")
        self.export_button.setToolTip("Write the accepted fits of this day to a CSV file, with their errors")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.plots = FitPlots()
        self.table = QTableWidget(0, len(_TABLE_COLUMNS))
        self.table.setHorizontalHeaderLabels(_TABLE_COLUMNS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setToolTip("Select a model to draw it")
        self._enable_steps(False)

    def _lay_out(self) -> None:
        choices, steps = QGridLayout(), QHBoxLayout()
        for i, (label, widget) in enumerate((("Ions", self.species), ("Day", self.day), ("Plot", self.quantity),
                                             ("Model", self.model), ("Noise floor", self.floor))):
            choices.addWidget(QLabel(label), i // 3, 2 * (i % 3))
            choices.addWidget(widget, i // 3, 2 * (i % 3) + 1)
        choices.addWidget(self.export_button, 1, 7)
        choices.setColumnStretch(6, 1)
        for widget in (self.previous_button, self.slider, self.next_button, self.fitted_only):
            steps.addWidget(widget)
        inspector = QWidget()
        layout = QVBoxLayout(inspector)
        layout.addLayout(choices)
        layout.addLayout(steps)
        layout.addWidget(self.status)
        layout.addWidget(self.plots, stretch=1)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                  + int((_ROWS_SHOWN + 0.6) * self.table.verticalHeader().defaultSectionSize()))
        layout.addWidget(self.table)
        self.tabs = QTabWidget()
        self.tabs.addTab(inspector, "Inspector")
        self.tabs.addTab(_method_doc(), "Method")
        QVBoxLayout(self).addWidget(self.tabs)

    def _connect(self) -> None:
        for combo in (self.species, self.day, self.model, self.floor):
            combo.currentIndexChanged.connect(self._load)
        self.quantity.currentIndexChanged.connect(lambda: self.plots.set_quantity(self.quantity.currentData()))
        self.table.itemSelectionChanged.connect(self._draw_selected_model)
        self.slider.valueChanged.connect(self._show_record)
        self.previous_button.clicked.connect(lambda: self.slider.setValue(self.slider.value() - 1))
        self.next_button.clicked.connect(lambda: self.slider.setValue(self.slider.value() + 1))
        self.fitted_only.toggled.connect(self._list_records)
        self.export_button.clicked.connect(self._export_day)

    @property
    def record(self) -> "int | None":
        return self._records[self.slider.value()] if self._records else None

    def view_of(self, record: int) -> RecordView:
        species, floor, day = self._day_data
        return record_view(day.spectra, day.fits, record, species, floor)

    def show_time(self, time: float, species: "str | None" = None) -> None:
        """Go to the record closest to `time`, whatever its day, keeping the ions unless given."""
        self._goal_time = time
        with QSignalBlocker(self.day), QSignalBlocker(self.species):
            if species is not None:
                self.species.setCurrentIndex(self.species.findData(species))
            self.day.setCurrentIndex(self._index_of_day(_utc(time).date()))
        self.show_inspector_tab()
        if self._day_request == self._request() and not self.loading:
            self._list_records()
        else:
            self._load()

    def show_inspector_tab(self) -> None:
        self.tabs.setCurrentIndex(0)

    def show_method_tab(self) -> None:
        self.tabs.setCurrentIndex(1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._day_data is None:
            self._load()

    def _index_of_day(self, day: date) -> int:
        days = [self.day.itemData(i) for i in range(self.day.count())]  # findData never matches a Python date
        if day not in days:
            self.day.addItem(str(day), day)
            return len(days)
        return days.index(day)

    def _request(self) -> tuple:
        return (self.species.currentData(), self.day.currentData(), self.model.currentData(), self.floor.currentData())

    def _load(self, *_) -> None:
        self._enable_steps(False)
        self.status.setText(f"Fitting {self.species.currentText()} on {self.day.currentData()}… "
                            "The first time can take a minute.")
        if not self.loading:  # else the end of the running load asks for the last choice
            self.loading = True
            self._loader.load(self._request())

    def _on_day_loaded(self, result: tuple) -> None:
        request, loaded = result
        self.loading = False
        if request != self._request():
            self._load()
        elif loaded.error:
            self._day_data = self._day_request = None
            self._show_nothing(loaded.error)
        else:
            self._day_request = request
            self._show_day(request[0], request[3], loaded)

    def _show_nothing(self, why: str) -> None:
        self._records = []
        self._enable_steps(False)
        self.plots.clear()
        self.table.setRowCount(0)
        self.status.setText(why)

    def _show_day(self, species: str, floor: str, loaded) -> None:
        self._day_data = (species, floor, loaded)
        self.plots.set_ranges(day_ranges(loaded.spectra, species, floor))
        self._list_records()

    def _list_records(self, *_) -> None:
        if self._day_data is None or self.loading:
            return
        day = self._day_data[2]
        self._records = inspectable_records(day.fits, self.fitted_only.isChecked())
        if not self._records:
            self._show_nothing("No record of this day has a fit. Untick “Only records with a fit” to see them all.")
            return
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, len(self._records) - 1)
            self.slider.setValue(self._position_to_show(day.spectra.time))
        self._show_record()

    def _position_to_show(self, times) -> int:
        return 0 if self._goal_time is None else nearest_record(self._records, times, self._goal_time)

    def _show_record(self, *_) -> None:
        if self.loading or not self._records:
            return
        view = self.view_of(self.record)
        self._goal_time = view.time
        self._fill_table(view)
        self._draw(view, 0)
        self._enable_steps(True)
        self.status.setText(self._describe(view))
        self.record_shown.emit(view.time)

    def _draw(self, view: RecordView, candidate: int) -> None:
        self.plots.show_record(view, SPECIES_MASS_TABLE[self._day_data[0]][0], candidate)

    def _draw_selected_model(self) -> None:
        if self.record is not None and self.table.selectedItems():
            self._draw(self.view_of(self.record), self.table.currentRow())

    def _describe(self, view: RecordView) -> str:
        return (f"{SPECIES_LABELS[self._day_data[0]]}, {_utc(view.time):%Y-%m-%d %H:%M:%S} UTC "
                f"(record {self.record + 1} of {len(self._day_data[2].spectra.time)}): {view.verdict}. "
                f"{int(view.used.sum())} of {len(view.used)} points used.")

    def _export_day(self) -> None:
        species, day, model, floor = self._day_request
        path, _ = QFileDialog.getSaveFileName(self, "Export the fits of this day", f"msa_{species}_{day}.csv",
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            count = write_moments(path, self._day_data[2].fits, species, day, model, floor)
        except OSError as e:
            self.status.setText(f"{path} could not be written: {e.strerror}")
        else:
            self.status.setText(f"{count} fits written to {path}")

    def _enable_steps(self, enabled: bool) -> None:
        self.export_button.setEnabled(enabled)
        self.slider.setEnabled(enabled)
        self.previous_button.setEnabled(enabled and self.slider.value() > 0)
        self.next_button.setEnabled(enabled and self.slider.value() < self.slider.maximum())

    def _fill_table(self, view: RecordView) -> None:
        rows = _table_rows(view)
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    item = QTableWidgetItem(text)
                    item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                    self.table.setItem(r, c, item)
            self.table.selectRow(0)
        self.table.resizeColumnsToContents()
