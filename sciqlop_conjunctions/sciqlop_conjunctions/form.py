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
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from . import catalog, cme
from .chooser import CatalogField
from .conditions import RADIAL_ALIGNMENT
from .model import Condition, ConditionUse, InvalidSearch, Limit, Search, from_epoch
from .orbits import unknown_body
from .measurements import SPEED_PRODUCTS
from .presentation import explain, unit_of
from .widgets import Help, link_button, menu_button

Coverage = Mapping[str, tuple[datetime, datetime]]
_HOUR = 3600.0
_LINES_SHOWN = 6
_ONLY_DURING = ("Keeps only the conjunctions that overlap an event of a catalog, such as a list of CMEs, "
                "at the time the reference sees them.")
_FAR = ("Voyager_1", "Voyager_2", "Pioneer10", "Pioneer11")
_USUAL_PARTNERS = [body for body in SPEED_PRODUCTS if body not in _FAR]
_LAST_WIND = {"Helios1": datetime(1981, 12, 31, tzinfo=timezone.utc),
              "ULYSSES": datetime(2009, 6, 30, tzinfo=timezone.utc)}
"""3DView gives their orbits for years after they stopped measuring."""
_WITH_CMES = ["Parker Solar Probe", "Solar Orbiter", "BepiColombo", "WIND", "Stereo-A", "Stereo-B", "MESSENGER", "Venus", "Juno", "MAVEN",
              "ULYSSES"]
OTHER_LIST = "From another list…"
_TRAVEL = timedelta(days=30)  # the first CME of a partner may have passed the reference that long before
_LAST_YEARS = timedelta(days=730)  # the orbits of a dozen spacecraft over decades take minutes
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


_Built = tuple[QWidget, Callable[[], dict[str, Any]], Callable[[Any], None]]


def _known_name(typed: str, bodies: Coverage) -> Optional[str]:
    return next((b for b in bodies if b.lower() == typed.strip().lower()), None)


def _form_layout() -> QFormLayout:
    """The same everywhere: on macOS the fields would keep their own width, and the form would be centered."""
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
    return form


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
        self._description = info.description or ""
        self._special = info.json_schema_extra.get("widget") if isinstance(info.json_schema_extra, Mapping) else None
        self.widget, self._read, self.show = self._build()
        self.widget.setAccessibleName(self.title)
        self.widget.setToolTip(info.description or self.widget.toolTip())

    def _build(self) -> _Built:
        if self._special == "catalogs":
            lists = _Lists(self._description)
            return lists, lambda: {self.name: lists.chosen()} if lists.chosen() else {}, lists.choose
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


class _Lists(QWidget):
    """The list of CMEs used for each spacecraft: the usual one, unless another is chosen."""

    def __init__(self, hint: str):
        super().__init__()
        self._hint = hint
        self._chosen: dict[str, str] = {}
        self.fields: dict[str, CatalogField] = {}
        self._rows = _form_layout()
        self._rows.setContentsMargins(0, 0, 0, 0)
        self.setLayout(self._rows)

    def chosen(self) -> dict[str, str]:
        self._chosen |= {body: field.path() for body, field in self.fields.items()}
        return {body: path for body, path in self._chosen.items() if path and body in self.fields}

    def choose(self, chosen: Mapping[str, str]) -> None:
        self._chosen = dict(chosen)
        for body, field in self.fields.items():
            field.choose(self._chosen.get(body))

    def choose_for(self, body: str, path: str) -> None:
        self.choose(self.chosen() | {body: path})

    def set_spacecraft(self, bodies: list[str]) -> None:
        if list(self.fields) == bodies:
            return
        self.chosen()
        paths = catalog.paths()
        while self._rows.rowCount():
            self._rows.removeRow(0)
        self.fields = {body: self._field(body, paths) for body in bodies}

    def _field(self, body: str, paths: list[str]) -> CatalogField:
        field = CatalogField(catalog.paths, title=f"CMEs seen by {body}", hint=self._hint,
                             nothing="ICMECAT" if cme.default_list(body, paths) else "Choose a list")
        field.choose(self._chosen.get(body))
        self._rows.addRow(body, field)
        return field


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
        self.help = Help(condition.description)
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
        top.addWidget(self.help, 1)
        top.addWidget(self.remove, 0, Qt.AlignTop)
        fields = _form_layout()
        fields.addRow(self.condition.quantity, self._limits_row())
        for field in self._fields.values():
            if isinstance(field.widget, _Lists):  # as wide as the box, for the names to be read
                fields.addRow(QLabel(field.title))
                fields.addRow(field.widget)
            else:
                fields.addRow(field.title, _with_unit(field.widget, field.unit))
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(fields)

    def _limits_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.minimum, QLabel("to"), self.maximum, *([QLabel(self.condition.unit)] if self.condition.unit else [])):
            layout.addWidget(widget, 1 if isinstance(widget, QLineEdit) else 0)
        return row

    def field(self, name: str) -> QWidget:
        return self._fields[name].widget

    def set_spacecraft(self, bodies: list[str]) -> None:
        for lists in self.findChildren(_Lists):
            lists.set_spacecraft(bodies)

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
        QShortcut(QKeySequence.Delete, self._list, self._remove_selected, context=Qt.WidgetShortcut)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.entry, self._list):
            layout.addWidget(widget)
        self.changed.connect(self._fit_list)
        self._fit_list()

    def _fit_list(self) -> None:
        """No room for nobody, then a line each up to a limit."""
        count = self._list.count()
        self._list.setVisible(count > 0)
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
            item = QListWidgetItem()
            item.setToolTip(f"Orbit known from {_period_text(self._bodies[name])}")
            item.setData(Qt.UserRole, name)
            item.setData(Qt.AccessibleTextRole, name)
            line = self._line(name, item)
            item.setSizeHint(line.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, line)
        self.changed.emit()

    def _line(self, name: str, item: QListWidgetItem) -> QWidget:
        line = QWidget()
        remove = QToolButton(text="×", autoRaise=True)
        remove.setAccessibleName(f"Remove {name}")
        remove.setToolTip(f"Remove {name}")
        remove.clicked.connect(lambda: self._take([item]))
        layout = QHBoxLayout(line)
        layout.setContentsMargins(6, 0, 2, 0)
        layout.addWidget(QLabel(name, textFormat=Qt.PlainText), 1)
        layout.addWidget(remove)
        return line

    def remove_buttons(self) -> dict[str, QToolButton]:
        items = (self._list.item(i) for i in range(self._list.count()))
        return {item.data(Qt.UserRole): self._list.itemWidget(item).findChild(QToolButton) for item in items}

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
        self._take(self._list.selectedItems())

    def _take(self, items: list[QListWidgetItem]) -> None:
        for item in items:
            self._list.takeItem(self._list.row(item))
        self.changed.emit()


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
    return from_epoch(edit.dateTime().toSecsSinceEpoch())


class SearchForm(QWidget):
    message = Signal(str)

    def __init__(self, offered: Callable[[], list[Condition]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._offered = offered
        self._bodies: Coverage = {}
        self.conditions: list[ConditionBox] = []
        self.reference = _body_box("Reference")
        self.reference.lineEdit().setPlaceholderText("Type the name of a spacecraft")
        self.reference.editTextChanged.connect(self._show_coverage)
        self._coverage = QLabel()
        self.partners = PartnerList()
        self.partners.refused.connect(self.message)
        self.partners.changed.connect(lambda: self.message.emit(""))
        self.partners.changed.connect(self._show_match)
        self.partners.changed.connect(self._tell_spacecraft)
        self.reference.editTextChanged.connect(self._tell_spacecraft)
        self.match = _steady(QComboBox())
        self.match.addItem("with any of the partners", "any")
        self.match.addItem("with all the partners at once", "all")
        self.start, self.stop = _moment("From"), _moment("To")
        self.during = CatalogField(lambda: catalog.paths(), title="Only during", nothing="Any time", hint=_ONLY_DURING)
        self.merge_gap = _hours("Join events closer than", "Two events separated by less than this become one")
        self.min_duration = _hours("Ignore events shorter than", "Events shorter than this are left out")
        self.measured_wind = QCheckBox("Look up the measured solar wind speed")
        self.measured_wind.setToolTip("Adds to each event the median speed measured at each spacecraft, from hourly data "
                                      "on CDAWeb (or SPAN-i when Parker Solar Probe has none), and how much of the "
                                      "event was measured")
        self.more = QToolButton(autoRaise=True, checkable=True, toolButtonStyle=Qt.ToolButtonTextBesideIcon)
        self.more.toggled.connect(self._fold)
        self.during.changed.connect(self._count_options)
        self.merge_gap.valueChanged.connect(self._count_options)
        self.min_duration.valueChanged.connect(self._count_options)
        self.measured_wind.toggled.connect(self._count_options)
        self.usual_partners = link_button("Add the solar wind spacecraft")
        self.usual_partners.setToolTip("Those that could measure the wind in the chosen period, among "
                                       + ", ".join(_USUAL_PARTNERS))
        self.usual_partners.clicked.connect(self._add_usual_partners)
        self.all_dates = link_button("All dates with known orbits")
        self.all_dates.clicked.connect(self._choose_all_dates)
        self._boxes = QVBoxLayout()
        self._add_condition = menu_button("Add a condition", self._fill_menu, wide=True)
        self._lay_out()
        self._show_coverage("")
        self._fold(False)
        self._count_options()
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        self.set_period(today - timedelta(days=365), today)
        self.add_condition(RADIAL_ALIGNMENT.id)

    def _lay_out(self) -> None:
        who = self._who = _form_layout()
        who.addRow("Reference", self.reference)
        who.addRow("", self._coverage)
        who.addRow("Partners", self.partners)
        who.addRow("", self.usual_partners)
        who.addRow("Find events", self.match)
        who.addRow("From (UTC)", self.start)
        who.addRow("To (UTC)", self.stop)
        who.addRow("", self.all_dates)
        self._show_match()
        self._options = QWidget()
        events = _form_layout()
        events.setContentsMargins(0, 0, 0, 0)
        self._options.setLayout(events)
        events.addRow("Only during", self.during)
        events.addRow("Join events closer than", self.merge_gap)
        events.addRow("Ignore events shorter than", self.min_duration)
        events.addRow(self.measured_wind)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 9, 4, 9)
        layout.addLayout(who)
        layout.addLayout(self._boxes)
        layout.addWidget(self._add_condition)
        layout.addWidget(self.more, 0, Qt.AlignLeft)
        layout.addWidget(self._options)
        layout.addStretch(1)

    def _fold(self, open: bool) -> None:
        self.more.setArrowType(Qt.DownArrow if open else Qt.RightArrow)
        self._options.setVisible(open)

    def _count_options(self, *_) -> None:
        """Folded, they still change what is found."""
        used = sum(map(bool, (self.during.path(), self.merge_gap.value(), self.min_duration.value(), self.measured_wind.isChecked())))
        self.more.setText(f"More options ({used} in use)" if used else "More options")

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
        self._coverage.setText(f"Orbit known from {_period_text(known)}" if known else "")
        self._who.setRowVisible(self._coverage, known is not None)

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
        self._tell_spacecraft()
        self._boxes.addWidget(box)
        return box

    def spacecraft(self) -> list[str]:
        """The reference, if it is known, then the partners."""
        reference = _known_name(self.reference.currentText(), self._bodies)
        return [*([reference] if reference else []), *(p for p in self.partners.names() if p != reference)]

    def _tell_spacecraft(self, *_) -> None:
        for box in self.conditions:
            box.set_spacecraft(self.spacecraft())

    def _remove_condition(self, box: ConditionBox) -> None:
        self.conditions.remove(box)
        box.hide()
        box.deleteLater()

    def known_reference(self) -> str:
        reference = _known_name(self.reference.currentText(), self._bodies)
        if reference is None:
            raise InvalidSearch("Choose a reference spacecraft first.")
        return reference

    def _same_cme_box(self) -> Optional[ConditionBox]:
        return next((b for b in self.conditions if b.condition.id == cme.SAME_CME.id), None)

    def same_cme_lists(self) -> tuple[str, list[str], dict[str, str]]:
        """The reference, the partners to look at, all of them when none is chosen, and the lists chosen here."""
        self.partners.take_typed()
        reference = self.known_reference()
        paths = catalog.paths()
        listed = [b for b in _WITH_CMES if b in self._bodies and b != reference and cme.default_list(b, paths)]
        box = self._same_cme_box()
        return reference, self.partners.names() or listed, box.use().params.get("catalogs", {}) if box else {}

    def show_same_cme(self, reference: str, path: Optional[str], covered: Coverage) -> None:
        """Asks for the same CMEs, with the partners and the period that have lists, and the list just chosen for the reference if any.
        Raises InvalidSearch when there are none."""
        if reference not in covered:
            raise InvalidSearch(f"{reference}: {cme.NO_LIST} with \"{OTHER_LIST}\".")
        partners = [b for b in covered if b != reference]
        chosen = bool(self.partners.names())
        if not partners:
            raise InvalidSearch(f"No partner has a list of CMEs. For each of them, {cme.NO_LIST.split('. ', 1)[1]} in the condition \"{cme.SAME_CME.label}\".")
        self._cover(covered[reference], [covered[p] for p in partners])
        start, stop = _to_datetime(self.start), _to_datetime(self.stop)
        for partner in (p for p in partners if not chosen and covered[p][0] - _TRAVEL < stop and covered[p][1] + _TRAVEL > start):
            self.partners.add(partner)
        if self._same_cme_box() is None:
            for box in list(self.conditions):
                self._remove_condition(box)
            self.add_condition(cme.SAME_CME.id)
        if path:
            self._same_cme_box().field("catalogs").choose_for(reference, path)

    def _cover(self, reference: tuple[datetime, datetime], partners: list[tuple[datetime, datetime]]) -> None:
        """Keeps the period if the lists cover a part of it. If not, the last years they cover, in whole days."""
        first = max(reference[0], min(p[0] for p in partners) - _TRAVEL).replace(hour=0, minute=0, second=0, microsecond=0)
        last = min(reference[1], max(p[1] for p in partners) + _TRAVEL).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        if last <= first:
            raise InvalidSearch("The lists of CMEs of these spacecraft have no date in common.")
        if _to_datetime(self.stop) <= first or _to_datetime(self.start) >= last:
            self.set_period(max(first, last - _LAST_YEARS), last)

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
                          during=self.during.path())
        except ValidationError as e:
            raise InvalidSearch(explain(e, Search)) from e
