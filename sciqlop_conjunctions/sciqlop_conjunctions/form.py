"""The search form. A condition's fields come from its own description, so a contributed one needs no widget."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from enum import Enum
from types import UnionType
from typing import Any, Callable, Literal, Mapping, Optional, Union, get_args, get_origin

from pydantic import ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined
from PySide6.QtCore import QDateTime, QEvent, QObject, Qt, QTimer, QTimeZone, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDateTimeEdit, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from . import catalog
from .conditions import RADIAL_ALIGNMENT
from .model import Condition, ConditionUse, InvalidSearch, Limit, Search
from .orbits import unknown_body
from .measurements import SPEED_PRODUCTS
from .presentation import explain, unit_of

Coverage = Mapping[str, tuple[datetime, datetime]]
_HOUR = 3600.0
_LINES_SHOWN = 6
_FAR = ("Voyager_1", "Voyager_2", "Pioneer10", "Pioneer11")
_USUAL_PARTNERS = [body for body in SPEED_PRODUCTS if body not in _FAR]
_LAST_WIND = {"Helios1": datetime(1981, 12, 31, tzinfo=timezone.utc),
              "ULYSSES": datetime(2009, 6, 30, tzinfo=timezone.utc)}
"""3DView gives their orbits for years after they stopped measuring."""
_READ_FROM_TEXT = (int, float, str, date, datetime)


class _WheelScrollsTheForm(QObject):
    """Leaves the wheel to the form: scrolling it must not change the fields that pass under the pointer."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Wheel:
            event.ignore()
            return True
        return False


def _steady(widget: QWidget) -> QWidget:
    widget.installEventFilter(_WheelScrollsTheForm(widget))
    return widget


class _BodyBox(QComboBox):
    """The arrows open the list: they would otherwise choose the next name at once."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.showPopup()
        else:
            super().keyPressEvent(event)


def _period_text(coverage: tuple[datetime, datetime]) -> str:
    return f"{coverage[0]:%Y-%m-%d} to {coverage[1]:%Y-%m-%d}"


def _wrapped(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


_Built = tuple[QWidget, Callable[[], dict[str, Any]], Callable[[Any], None]]


def _known_name(typed: str, bodies: Coverage) -> Optional[str]:
    return next((b for b in bodies if b.lower() == typed.strip().lower()), None)


def _body_box(name: str) -> QComboBox:
    box = _steady(_BodyBox())
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.NoInsert)
    box.setAccessibleName(name)
    box.lineEdit().setAccessibleName(name)
    box.completer().setFilterMode(Qt.MatchContains)
    box.completer().setCompletionMode(QCompleter.PopupCompletion)
    box.setMinimumContentsLength(16)
    return box


def _offer(box: QComboBox, bodies: Coverage) -> None:
    typed = box.currentText()
    box.clear()
    box.addItems(sorted(bodies, key=str.lower))
    box.setCurrentIndex(-1)
    box.setEditText(typed)


def _plain(value: Any) -> str:
    """Every digit of a number, without a useless '.0'."""
    return repr(value).removesuffix(".0") if isinstance(value, float) else str(value)


def _choose(combo: QComboBox, values: list[tuple[str, Any]], chosen: Any) -> None:
    """A saved Enum comes back as its value."""
    chosen = getattr(chosen, "value", chosen)
    combo.setCurrentIndex(next((i for i, (_, value) in enumerate(values) if getattr(value, "value", value) == chosen), 0))


def _choices(values: list[tuple[str, Any]], default: Any) -> QComboBox:
    combo = _steady(QComboBox())
    for text, value in values:
        combo.addItem(text, value)
    _choose(combo, values, default)
    return combo


class _CatalogBox(QComboBox):
    """The catalogs SciQLop knows when it is opened."""

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Only during")
        self.setToolTip("Keeps only the conjunctions that overlap an event of this catalog, such as a list of CMEs, "
                        "at the time the reference sees them")
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choose(None)

    def _offer(self, paths: list[str], chosen: Optional[str]) -> None:
        self.clear()
        self.addItem("Any time", None)
        for path in dict.fromkeys([*paths, *([chosen] if chosen else [])]):
            self.addItem(" / ".join(path.split("//")[1:]), path)
        self.setCurrentIndex(max(0, self.findData(chosen)) if chosen else 0)

    def choose(self, path: Optional[str]) -> None:
        self._offer([], path)

    def showPopup(self) -> None:
        self._offer(catalog.paths(), self.currentData())
        super().showPopup()


class _Field:
    """One parameter: its widget, and how to read it and show a value in it. Text is read by Pydantic, which knows the type."""

    def __init__(self, name: str, info: FieldInfo):
        self.name = name
        self.title = info.title or name.replace("_", " ").capitalize()
        self.unit = unit_of(info)
        self._default = info.get_default(call_default_factory=True)
        self._required = info.is_required()
        kinds = get_args(info.annotation) if get_origin(info.annotation) in (Union, UnionType) else (info.annotation,)
        self._none_allowed = type(None) in kinds
        self._kinds = [k for k in kinds if k is not type(None)]
        self.widget, self._read, self.show = self._build()
        self.widget.setAccessibleName(self.title)
        self.widget.setToolTip(info.description or self.widget.toolTip())

    def _build(self) -> _Built:
        kind = self._kinds[0] if len(self._kinds) == 1 else None
        if kind is bool and not self._none_allowed:
            check = QCheckBox()
            check.setChecked(self._default is True)
            return check, lambda: {self.name: check.isChecked()}, lambda value: check.setChecked(value is True)
        choices = self._listed(kind)
        if choices and not self._none_allowed:
            combo = _choices(choices, self._default)
            return combo, lambda: {self.name: choices[combo.currentIndex()][1]}, lambda value: _choose(combo, choices, value)
        if all(k in _READ_FROM_TEXT for k in self._kinds):
            return self._text_field()
        return self._closed_field()

    @staticmethod
    def _listed(kind: Any) -> list[tuple[str, Any]]:
        if get_origin(kind) is Literal:
            return [(str(choice), choice) for choice in get_args(kind)]
        if isinstance(kind, type) and issubclass(kind, Enum):
            return [(str(choice.value), choice) for choice in kind]
        return []

    def _text_field(self) -> _Built:
        edit = QLineEdit("" if self._default in (None, PydanticUndefined) else _plain(self._default))
        edit.setPlaceholderText("optional" if self._none_allowed else "")

        def read() -> dict[str, Any]:
            text = edit.text().strip()
            if text:
                return {self.name: text}
            if not self._none_allowed:
                raise InvalidSearch(f"{self.title}: this field is empty")
            return {} if self._default is None else {self.name: None}
        return edit, read, lambda value: edit.setText("" if value is None else _plain(value))

    def _closed_field(self) -> _Built:
        """For what a line of text cannot give, such as a list: the default is used."""
        shown: dict[str, Any] = {}
        edit = QLineEdit("" if self._required else str(self._default))
        edit.setEnabled(False)
        edit.setToolTip("Can only be changed from a notebook")

        def read() -> dict[str, Any]:
            if self._required and not shown:
                raise InvalidSearch(f"{self.title}: this can only be given from a notebook")
            return dict(shown)

        def show(value: Any) -> None:
            shown[self.name] = value
            edit.setText(str(value))
        return edit, read, show

    def given(self) -> dict[str, Any]:
        """The parameter by name, or nothing to leave it at its default. Raises InvalidSearch if it is missing."""
        return self._read()


def _with_unit(widget: QWidget, unit: str) -> QWidget:
    if not unit:
        return widget
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget, 1)
    layout.addWidget(QLabel(unit))
    return row


class ConditionBox(QGroupBox):
    removed = Signal()

    def __init__(self, condition: Condition, parent: Optional[QWidget] = None):
        super().__init__(condition.label, parent)
        self.condition = condition
        self.minimum = self._limit_edit("at least", condition.default_limit.min)
        self.maximum = self._limit_edit("at most", condition.default_limit.max)
        self._fields = {name: _Field(name, info) for name, info in condition.params.model_fields.items()}
        self.remove = QToolButton(text="Remove", autoRaise=True)
        self.remove.setAccessibleName(f"Remove the condition {condition.label}")
        self.remove.clicked.connect(self.removed)
        self._lay_out()

    def _limit_edit(self, bound: str, default: Optional[float]) -> QLineEdit:
        edit = QLineEdit("" if default is None else _plain(default))
        edit.setPlaceholderText("no limit")
        edit.setAccessibleName(f"{self.condition.quantity} {bound}")
        return edit

    def _lay_out(self) -> None:
        top = QHBoxLayout()
        top.addWidget(_wrapped(self.condition.description), 1)
        top.addWidget(self.remove, 0, Qt.AlignTop)
        fields = QFormLayout()
        quantity, unit = self.condition.quantity, self.condition.unit
        fields.addRow(f"{quantity} at least", _with_unit(self.minimum, unit))
        fields.addRow(f"{quantity} at most", _with_unit(self.maximum, unit))
        for field in self._fields.values():
            fields.addRow(field.title, _with_unit(field.widget, field.unit))
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(fields)

    def field(self, name: str) -> QWidget:
        return self._fields[name].widget

    def show(self, use: ConditionUse) -> None:
        if use.limit is not None:
            for edit, bound in ((self.minimum, use.limit.min), (self.maximum, use.limit.max)):
                edit.setText("" if bound is None else _plain(bound))
        for name, value in use.params.items():
            if name in self._fields:
                self._fields[name].show(value)

    def _limit(self) -> Limit:
        return Limit(min=self.minimum.text().strip() or None, max=self.maximum.text().strip() or None)

    def use(self) -> ConditionUse:
        """What the box asks for. Raises InvalidSearch in the words of the box."""
        try:
            given = {k: v for field in self._fields.values() for k, v in field.given().items()}
            params = self.condition.params.model_validate(given)
            return ConditionUse(id=self.condition.id, limit=self._limit(), params=params.model_dump(include=set(given)))
        except ValidationError as e:
            model = self.condition.params if e.title == self.condition.params.__name__ else Limit
            raise InvalidSearch(f"{self.condition.label}: {explain(e, model)}") from e
        except InvalidSearch as e:
            raise InvalidSearch(f"{self.condition.label}: {e}") from e


class PartnerList(QWidget):
    """The spacecraft chosen so far, and a field to add one."""
    refused = Signal(str)
    changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._bodies: Coverage = {}
        self.entry = _body_box("Add a partner")
        self.entry.lineEdit().setPlaceholderText("Add a spacecraft or a planet")
        # Picking a completion emits both, and changes the text in between: wait until Qt is done
        self._entered = QTimer(self, singleShot=True, interval=0)
        self._entered.timeout.connect(self._add_entered)
        self.entry.lineEdit().returnPressed.connect(self._entered.start)
        self.entry.activated.connect(self._entered.start)
        self._list = QListWidget()
        self._list.setAccessibleName("Partners")
        self._list.setSelectionMode(QListWidget.ExtendedSelection)
        self._remove = QToolButton(text="Remove selected")
        self._remove.clicked.connect(self._remove_selected)
        self._list.itemSelectionChanged.connect(self._show_remove)
        QShortcut(QKeySequence.Delete, self._list, self._remove_selected, context=Qt.WidgetShortcut)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.entry, self._list, self._remove):
            layout.addWidget(widget)
        self._show_remove()
        self.changed.connect(self._fit_list)
        self._fit_list()

    def _fit_list(self) -> None:
        """No room for nobody, then a line each up to a limit."""
        count = self._list.count()
        self._list.setVisible(count > 0)
        self._remove.setVisible(count > 0)
        if count:
            self._list.setFixedHeight(min(count, _LINES_SHOWN) * self._list.sizeHintForRow(0) + 2 * self._list.frameWidth() + 4)

    def set_bodies(self, bodies: Coverage) -> None:
        self._bodies = bodies
        _offer(self.entry, bodies)

    def names(self) -> list[str]:
        return [self._list.item(i).data(Qt.UserRole) for i in range(self._list.count())]

    def add(self, typed: str) -> None:
        try:
            self._add(typed)
        except InvalidSearch as e:
            self.refused.emit(str(e))

    def _add(self, typed: str) -> None:
        name = _known_name(typed, self._bodies)
        if name is None:
            raise unknown_body(typed.strip(), self._bodies)
        if name not in self.names():
            item = QListWidgetItem(name)
            item.setToolTip(f"Orbit known from {_period_text(self._bodies[name])}")
            item.setData(Qt.UserRole, name)
            self._list.addItem(item)
        self.changed.emit()

    def clear(self) -> None:
        self._list.clear()
        self.changed.emit()

    def take_typed(self) -> None:
        """Adds what is in the field, if anything. Raises InvalidSearch, and leaves it there, if it is unknown."""
        typed = self.entry.currentText()
        if typed.strip():
            self._add(typed)
            self.entry.setCurrentIndex(-1)
            self.entry.clearEditText()

    def _add_entered(self) -> None:
        try:
            self.take_typed()
        except InvalidSearch as e:
            self.refused.emit(str(e))

    def _remove_selected(self) -> None:
        for item in self._list.selectedItems():
            self._list.takeItem(self._list.row(item))
        self.changed.emit()

    def _show_remove(self) -> None:
        self._remove.setEnabled(bool(self._list.selectedItems()))


def _moment(name: str) -> QDateTimeEdit:
    edit = _steady(QDateTimeEdit())
    edit.setTimeZone(QTimeZone.utc())
    edit.setDisplayFormat("yyyy-MM-dd HH:mm")
    edit.setCalendarPopup(True)
    edit.setAccessibleName(name)
    return edit


def _hours(name: str, tip: str) -> QDoubleSpinBox:
    spin = _steady(QDoubleSpinBox(maximum=24 * 365, decimals=1, suffix=" h"))
    spin.setAccessibleName(name)
    spin.setToolTip(tip)
    return spin


def _to_datetime(edit: QDateTimeEdit) -> datetime:
    return datetime.fromtimestamp(edit.dateTime().toSecsSinceEpoch(), tz=timezone.utc)


class SearchForm(QWidget):
    message = Signal(str)

    def __init__(self, offered: Callable[[], list[Condition]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._offered = offered
        self._bodies: Coverage = {}
        self.conditions: list[ConditionBox] = []
        self.reference = _body_box("Reference")
        self.reference.editTextChanged.connect(self._show_coverage)
        self._coverage = QLabel()
        self.partners = PartnerList()
        self.partners.refused.connect(self.message)
        self.partners.changed.connect(lambda: self.message.emit(""))
        self.partners.changed.connect(self._show_match)
        self.match = _steady(QComboBox())
        self.match.addItem("with any of the partners", "any")
        self.match.addItem("with all the partners at once", "all")
        self.start, self.stop = _moment("From"), _moment("To")
        self.during = _steady(_CatalogBox())
        self.merge_gap = _hours("Join events closer than", "Two events separated by less than this become one")
        self.min_duration = _hours("Ignore events shorter than", "Events shorter than this are left out")
        self.measured_wind = QCheckBox("Look up the measured solar wind speed")
        self.measured_wind.setToolTip("Adds to each event the median speed measured at each spacecraft, from hourly data "
                                      "on CDAWeb (or SPAN-i when Parker Solar Probe has none), and how much of the "
                                      "event was measured")
        self.usual_partners = QPushButton("Add the solar wind spacecraft")
        self.usual_partners.setToolTip("Those that could measure the wind in the chosen period, among "
                                       + ", ".join(_USUAL_PARTNERS))
        self.usual_partners.clicked.connect(self._add_usual_partners)
        self.all_dates = QPushButton("All dates with known orbits")
        self.all_dates.clicked.connect(self._choose_all_dates)
        self._boxes = QVBoxLayout()
        self._add_condition = QPushButton("Add a condition")
        self._add_condition.setMenu(QMenu(self._add_condition))
        self._show_coverage("")
        self._add_condition.menu().aboutToShow.connect(self._fill_menu)
        self._lay_out()
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        self.set_period(today - timedelta(days=365), today)
        self.add_condition(RADIAL_ALIGNMENT.id)

    def _lay_out(self) -> None:
        who = self._who = QFormLayout()
        who.addRow("Reference", self.reference)
        who.addRow("", self._coverage)
        who.addRow("Partners", self.partners)
        who.addRow("", self.usual_partners)
        who.addRow("Find events", self.match)
        who.addRow("From (UTC)", self.start)
        who.addRow("To (UTC)", self.stop)
        who.addRow("", self.all_dates)
        who.addRow("Only during", self.during)
        self._show_match()
        events = QFormLayout()
        events.addRow("Join events closer than", self.merge_gap)
        events.addRow("Ignore events shorter than", self.min_duration)
        events.addRow(self.measured_wind)
        layout = QVBoxLayout(self)
        layout.addLayout(who)
        layout.addLayout(self._boxes)
        layout.addWidget(self._add_condition)
        layout.addLayout(events)
        layout.addStretch(1)

    def set_bodies(self, bodies: Coverage) -> None:
        self._bodies = bodies
        _offer(self.reference, bodies)
        self.partners.set_bodies(bodies)

    def _show_match(self) -> None:
        """Any or all is the same with a single partner."""
        self._who.setRowVisible(self.match, len(self.partners.names()) > 1)

    def set_period(self, start: datetime, stop: datetime) -> None:
        for edit, moment in ((self.start, start), (self.stop, stop)):
            seconds = int(moment.replace(tzinfo=moment.tzinfo or timezone.utc).timestamp())
            edit.setDateTime(QDateTime.fromSecsSinceEpoch(seconds, QTimeZone.utc()))

    def _add_usual_partners(self) -> None:
        start, stop, reference = _to_datetime(self.start), _to_datetime(self.stop), self.reference.currentText().strip().lower()
        for body in _USUAL_PARTNERS:
            known = self._bodies.get(body)
            if known and body.lower() != reference and known[0] < stop and min(known[1], _LAST_WIND.get(body, known[1])) > start:
                self.partners.add(body)

    def _choose_all_dates(self) -> None:
        """When the orbits of the reference and of all partners, or any of them, are known."""
        reference = _known_name(self.reference.currentText(), self._bodies)
        partners = [self._bodies[p] for p in self.partners.names()]
        if reference is None or not partners:
            self.message.emit("Choose a reference and a partner first.")
            return
        first, last = (max, min) if self.match.currentData() == "all" else (min, max)
        start = max(self._bodies[reference][0], first(p[0] for p in partners))
        stop = min(self._bodies[reference][1], last(p[1] for p in partners))
        if stop <= start:
            self.message.emit("There is no date when these orbits are all known.")
            return
        self.set_period(start, stop)
        self.message.emit("")

    def show_search(self, search: Search) -> None:
        """Fills the form, and says what is no longer available."""
        offered = {c.id for c in self._offered()}
        self.reference.setEditText(search.reference)
        self.partners.clear()
        for partner in (p for p in search.partners if p in self._bodies):
            self.partners.add(partner)
        self.match.setCurrentIndex(self.match.findData(search.match))
        self.set_period(search.start, search.stop)
        self.during.choose(search.during)
        self.merge_gap.setValue(search.merge_gap / _HOUR)
        self.min_duration.setValue(search.min_duration / _HOUR)
        for box in list(self.conditions):
            self._remove_condition(box)
        for use in (u for u in search.conditions if u.id in offered):
            self.add_condition(use.id).show(use)
        lost = [*(p for p in (search.reference, *search.partners) if p not in self._bodies),
                *(u.id for u in search.conditions if u.id not in offered)]
        self.message.emit(f"No longer available: {', '.join(lost)}" if lost else "")

    def _show_coverage(self, name: str) -> None:
        known = self._bodies.get(_known_name(name, self._bodies))
        self._coverage.setText(f"Orbit known from {_period_text(known)}" if known else "Type a name to find a spacecraft")

    def offered_conditions(self) -> list[Condition]:
        used = {box.condition.id for box in self.conditions}
        return [c for c in self._offered() if c.id not in used]

    def _fill_menu(self) -> None:
        menu = self._add_condition.menu()
        menu.clear()
        menu.setToolTipsVisible(True)
        for condition in self.offered_conditions():
            action = menu.addAction(condition.label)
            action.setToolTip(condition.description)
            action.triggered.connect(lambda _=False, id=condition.id: self.add_condition(id))

    def add_condition(self, id: str) -> ConditionBox:
        box = ConditionBox(next(c for c in self._offered() if c.id == id))
        box.removed.connect(lambda: self._remove_condition(box))
        self.conditions.append(box)
        self._boxes.addWidget(box)
        return box

    def _remove_condition(self, box: ConditionBox) -> None:
        self.conditions.remove(box)
        box.hide()
        box.deleteLater()

    def _require_choices(self) -> None:
        missing = [what for what, there in (("a reference spacecraft", self.reference.currentText().strip()),
                                            ("at least one partner", self.partners.names()),
                                            ("at least one condition", self.conditions)) if not there]
        if missing:
            raise InvalidSearch(f"Choose {' and '.join(missing)}.")

    def search(self) -> Search:
        """What the form asks for. Raises InvalidSearch with what is missing or wrong."""
        self.partners.take_typed()
        self._require_choices()
        reference = self.reference.currentText().strip()
        try:
            return Search(name="search", reference=_known_name(reference, self._bodies) or reference,
                          partners=self.partners.names(), start=_to_datetime(self.start), stop=_to_datetime(self.stop), match=self.match.currentData(),
                          conditions=[box.use() for box in self.conditions],
                          merge_gap=self.merge_gap.value() * _HOUR, min_duration=self.min_duration.value() * _HOUR,
                          during=self.during.currentData())
        except ValidationError as e:
            raise InvalidSearch(explain(e, Search)) from e
