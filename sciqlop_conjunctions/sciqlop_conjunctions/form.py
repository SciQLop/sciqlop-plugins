"""The search form. A condition's fields come from its own description, so a contributed one needs no widget."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Mapping, Optional, get_args, get_origin

from pydantic import ValidationError
from pydantic.fields import FieldInfo
from PySide6.QtCore import QDateTime, Qt, QTimeZone, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDateTimeEdit, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from .conditions import RADIAL_ALIGNMENT
from .model import Condition, ConditionUse, InvalidSearch, Limit, Search
from .orbits import unknown_body
from .presentation import explain

Coverage = Mapping[str, tuple[datetime, datetime]]
_HOUR = 3600.0


def _period_text(coverage: tuple[datetime, datetime]) -> str:
    return f"{coverage[0]:%Y-%m-%d} to {coverage[1]:%Y-%m-%d}"


def _wrapped(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def _body_box(name: str) -> QComboBox:
    box = QComboBox()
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


class _Field:
    """One parameter: its widget, and how to read it. Text is read by Pydantic, which knows the type."""

    def __init__(self, name: str, info: FieldInfo):
        self.title = info.title or name.replace("_", " ").capitalize()
        self.unit = (info.json_schema_extra or {}).get("unit", "")
        self.widget, self.read = self._build(info)
        self.widget.setAccessibleName(self.title)
        self.widget.setToolTip(info.description or "")

    @staticmethod
    def _build(info: FieldInfo) -> tuple[QWidget, Callable[[], Any]]:
        if info.annotation is bool:
            check = QCheckBox()
            check.setChecked(bool(info.default))
            return check, check.isChecked
        if get_origin(info.annotation) is Literal:
            combo = QComboBox()
            for choice in get_args(info.annotation):
                combo.addItem(str(choice), choice)
            combo.setCurrentText(str(info.default))
            return combo, combo.currentData
        required = info.default is not None
        edit = QLineEdit(f"{info.default:g}" if isinstance(info.default, float) else str(info.default) if required else "")
        edit.setPlaceholderText("" if required else "optional")
        return edit, lambda: edit.text().strip() or None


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
        edit = QLineEdit("" if default is None else f"{default:g}")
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

    def _limit(self) -> Limit:
        return Limit(min=self.minimum.text().strip() or None, max=self.maximum.text().strip() or None)

    def use(self) -> ConditionUse:
        """What the box asks for. Raises InvalidSearch in the words of the box."""
        given = {name: field.read() for name, field in self._fields.items()}
        try:
            params = self.condition.params.model_validate({k: v for k, v in given.items() if v is not None})
            return ConditionUse(id=self.condition.id, limit=self._limit(), params=params.model_dump(include={
                k for k, v in given.items() if v is not None}))
        except ValidationError as e:
            model = self.condition.params if e.title == self.condition.params.__name__ else Limit
            raise InvalidSearch(f"{self.condition.label}: {explain(e, model)}") from e


class PartnerList(QWidget):
    """The spacecraft chosen so far, and a field to add one."""
    refused = Signal(str)
    changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._bodies: Coverage = {}
        self._add = _body_box("Add a partner")
        self._add.lineEdit().setPlaceholderText("Add a spacecraft or a planet")
        self._add.lineEdit().returnPressed.connect(self._add_typed)
        self._add.activated.connect(self._add_typed)
        self._list = QListWidget()
        self._list.setAccessibleName("Partners")
        self._list.setSelectionMode(QListWidget.ExtendedSelection)
        self._list.setMaximumHeight(90)
        self._remove = QToolButton(text="Remove selected")
        self._remove.clicked.connect(self._remove_selected)
        self._list.itemSelectionChanged.connect(self._show_remove)
        QShortcut(QKeySequence.Delete, self._list, self._remove_selected, context=Qt.WidgetShortcut)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self._add, self._list, self._remove):
            layout.addWidget(widget)
        self._show_remove()

    def set_bodies(self, bodies: Coverage) -> None:
        self._bodies = bodies
        _offer(self._add, bodies)

    def names(self) -> list[str]:
        return [self._list.item(i).data(Qt.UserRole) for i in range(self._list.count())]

    def add(self, typed: str) -> None:
        name = next((b for b in self._bodies if b.lower() == typed.strip().lower()), None)
        if name is None:
            self.refused.emit(str(unknown_body(typed, self._bodies)))
            return
        if name not in self.names():
            item = QListWidgetItem(name)
            item.setToolTip(f"Orbit known from {_period_text(self._bodies[name])}")
            item.setData(Qt.UserRole, name)
            self._list.addItem(item)
        self.changed.emit()

    def clear(self) -> None:
        self._list.clear()
        self.changed.emit()

    def _add_typed(self, *_) -> None:
        typed = self._add.currentText()
        if typed.strip():
            self.add(typed)
            self._add.setCurrentIndex(-1)
            self._add.clearEditText()

    def _remove_selected(self) -> None:
        for item in self._list.selectedItems():
            self._list.takeItem(self._list.row(item))
        self.changed.emit()

    def _show_remove(self) -> None:
        self._remove.setEnabled(bool(self._list.selectedItems()))


def _moment(name: str) -> QDateTimeEdit:
    edit = QDateTimeEdit()
    edit.setTimeZone(QTimeZone.utc())
    edit.setDisplayFormat("yyyy-MM-dd HH:mm")
    edit.setCalendarPopup(True)
    edit.setAccessibleName(name)
    return edit


def _hours(name: str, tip: str) -> QDoubleSpinBox:
    spin = QDoubleSpinBox(maximum=24 * 365, decimals=1, suffix=" h")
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
        self.match = QComboBox()
        self.match.addItem("with any of the partners", "any")
        self.match.addItem("with all the partners at once", "all")
        self.start, self.stop = _moment("From"), _moment("To")
        self.merge_gap = _hours("Join events closer than", "Two events separated by less than this become one")
        self.min_duration = _hours("Ignore events shorter than", "Events shorter than this are left out")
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
        who = QFormLayout()
        who.addRow("Reference", self.reference)
        who.addRow("", self._coverage)
        who.addRow("Partners", self.partners)
        who.addRow("Find events", self.match)
        who.addRow("From (UTC)", self.start)
        who.addRow("To (UTC)", self.stop)
        events = QFormLayout()
        events.addRow("Join events closer than", self.merge_gap)
        events.addRow("Ignore events shorter than", self.min_duration)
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

    def set_period(self, start: datetime, stop: datetime) -> None:
        for edit, moment in ((self.start, start), (self.stop, stop)):
            seconds = int(moment.replace(tzinfo=moment.tzinfo or timezone.utc).timestamp())
            edit.setDateTime(QDateTime.fromSecsSinceEpoch(seconds, QTimeZone.utc()))

    def _show_coverage(self, name: str) -> None:
        known = self._bodies.get(name)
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
        self._require_choices()
        try:
            return Search(name="search", reference=self.reference.currentText().strip(), partners=self.partners.names(),
                          start=_to_datetime(self.start), stop=_to_datetime(self.stop), match=self.match.currentData(),
                          conditions=[box.use() for box in self.conditions],
                          merge_gap=self.merge_gap.value() * _HOUR, min_duration=self.min_duration.value() * _HOUR)
        except ValidationError as e:
            raise InvalidSearch(explain(e, Search)) from e
