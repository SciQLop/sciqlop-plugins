from __future__ import annotations
from html import escape
from itertools import groupby
from PySide6.QtCore import QUrl, Signal, Qt
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGridLayout,
    QPushButton, QScrollArea, QMenu, QToolButton,
    QTreeWidget, QTreeWidgetItem,
)
from .edits import format_value
from .memory import format_bytes
from .tree_model import VariableInfo
from .quality import QualityReport, TimeReport
from .lint import LintReport, LintIssue
from .presentation import compression_name, count_of, quality_summary, tooltip


# Room for a menu tool button's padding and arrow beside its text.
_MENU_BUTTON_EXTRA_WIDTH = 48
_USERS_SHOWN = 5
_ISSUE = Qt.UserRole + 1
_SEVERITIES = {"ERROR": ("Error", "#e94560"), "WARNING": ("Warning", "#d18a1f"), "INFO": ("Info", "#888888")}


def _wrapping(label: QLabel) -> QLabel:
    label.setWordWrap(True)
    label.setTextFormat(Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def _storage_facts(info: VariableInfo) -> dict[str, str]:
    """Only what is not usual."""
    facts = {"Size": f"{format_bytes(info.size)} in memory" if info.size else "",
             "Records": "one for the whole file (NRV)" if info.is_nrv else "",
             "Padding": "" if info.pad_value is None else format_value(info.pad_value),
             "Left out": f"{count_of(info.records_left_out, 'record')}, filled when reading"
                         if info.records_left_out else ""}
    return {name: text for name, text in facts.items() if text}


def _links(names: list[str]) -> str:
    return ", ".join(f'<a href="{escape(name)}">{escape(name)}</a>' for name in names)


def _with_children(item: QTreeWidgetItem) -> str:
    return "\n".join([item.text(0), *(f"  {item.child(i).text(0)}" for i in range(item.childCount()))])


class _AttributeLabel(QLabel):
    """An attribute's name or value: double-click to edit, right-click to edit, copy or delete."""
    edit_requested = Signal()
    delete_requested = Signal()

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.copied_text = text
        self.setToolTip("Double-click to edit, right-click for more")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

    def mouseDoubleClickEvent(self, event):
        self.edit_requested.emit()

    def _show_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Edit…", self.edit_requested.emit)
        menu.addAction("Copy", lambda: QGuiApplication.clipboard().setText(self.selectedText() or self.copied_text))
        menu.addAction("Delete", self.delete_requested.emit)
        menu.exec(self.mapToGlobal(pos))


class CdfInspectorWidget(QWidget):
    dependency_clicked = Signal(str)  # variable name
    plot_new_panel = Signal(str)      # variable name
    plot_to_panel = Signal(str, str)  # variable name, panel name
    send_to_console = Signal(str)     # variable name
    # variable name ("" for global attributes), attribute name
    edit_attribute = Signal(str, str)
    delete_attribute = Signal(str, str)
    add_attribute = Signal(str)       # variable name ("" for global attributes)
    export_data = Signal(str)         # variable name

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # Header
        self._header = QLabel("Select a variable")
        self._header.setStyleSheet("font-size: 14px; font-weight: bold;")
        self._header.setTextFormat(Qt.PlainText)
        self._header.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._description = _wrapping(QLabel())
        layout.addWidget(self._header)
        layout.addWidget(self._description)

        # One primary action: plot in a new panel; the menu has the other destinations.
        btn_layout = QHBoxLayout()
        self._plot = QToolButton()
        self._plot.setText("Plot")
        self._plot.setPopupMode(QToolButton.MenuButtonPopup)
        self._plot.setToolButtonStyle(Qt.ToolButtonTextOnly)
        # Stylesheets shrink a menu tool button to its arrow: leave room for the text.
        self._plot.setMinimumWidth(self._plot.fontMetrics().horizontalAdvance("Plot") + _MENU_BUTTON_EXTRA_WIDTH)
        self._plot.clicked.connect(self._on_new_panel)
        self._plot.setMenu(QMenu(self._plot))
        self._plot.menu().aboutToShow.connect(self._fill_plot_menu)
        btn_layout.addWidget(self._plot)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        # Attributes grid (scrollable)
        self._attrs_scroll = QScrollArea()
        self._attrs_scroll.setWidgetResizable(True)
        self._show_rows([])
        layout.addWidget(self._attrs_scroll, stretch=1)
        add_row = QHBoxLayout()
        self._btn_add_attribute = QPushButton("Add attribute…")
        self._btn_add_attribute.clicked.connect(lambda: self.add_attribute.emit(self._current_var or ""))
        add_row.addWidget(self._btn_add_attribute)
        add_row.addStretch()
        layout.addLayout(add_row)

        # Quality: one line, coloured only when something is missing
        self._quality_line = QLabel()
        self._quality_line.setToolTip("Values that are FILLVAL, outside VALIDMIN/VALIDMAX, and gaps in time")
        layout.addWidget(self._quality_line)

        # Lint section — collapsible toggle + tree
        self._lint_toggle = QPushButton("ISTP Conformance")
        self._lint_toggle.setFlat(True)
        self._lint_toggle.setStyleSheet("font-weight: bold; text-align: left;")
        self._lint_toggle.setCheckable(True)
        self._lint_toggle.setChecked(False)
        self._lint_toggle.toggled.connect(self._on_lint_toggled)
        self._lint_toggle.setVisible(False)
        layout.addWidget(self._lint_toggle)

        self._lint_tree = QTreeWidget()
        self._lint_tree.setHeaderHidden(True)
        self._lint_tree.setVisible(False)
        self._lint_tree.itemClicked.connect(self._on_issue_clicked)
        self._lint_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._lint_tree.customContextMenuRequested.connect(self._show_issue_menu)
        layout.addWidget(self._lint_tree, stretch=1)

        self._current_var = None
        self._panel_names: list[str] = []
        self._lint_report: LintReport | None = None
        self._lint_done = False
        self.links: dict[str, str] = {}
        self.used_by: list[str] = []
        self._set_enabled(False)

    def _set_enabled(self, enabled: bool):
        self._plot.setVisible(enabled)
        self._quality_line.setVisible(enabled and bool(self._quality_line.text()))

    @property
    def current_variable(self) -> str | None:
        return self._current_var

    def update_variable(self, info: VariableInfo, quality: QualityReport | None = None,
                        links: dict[str, str] | None = None, used_by: list[str] = ()):
        """`links`: the attributes naming a variable of the file. `used_by`: the variables naming this one."""
        self._description.setVisible(bool(info.catdesc))
        self._current_var, self.links, self.used_by = info.name, links or {}, list(used_by)
        self._quality_line.clear()
        self._header.setText(info.name)
        self._description.setText(info.catdesc)
        self._set_enabled(True)
        self._populate_attributes(info)
        if quality:
            self.update_quality(quality)
        self._update_lint_display()

    def _populate_attributes(self, info: VariableInfo):
        rows = [self._fact("Shape", str(info.shape)), self._fact("Type", str(info.cdf_type).rpartition(".")[2]),
                self._fact("Compression", compression_name(info.compression))]
        rows += [self._fact(name, text) for name, text in _storage_facts(info).items()]
        if self.used_by:
            rows.append((QLabel("Used by:"), self._users_label()))
        self._show_rows(rows + self._attribute_rows(info.all_attributes))

    def _show_rows(self, rows: list[tuple[QWidget, QWidget]]):
        container = QWidget()
        self._attrs_grid = QGridLayout(container)
        self._attrs_grid.setColumnStretch(1, 1)
        for row, (name, value) in enumerate(rows):
            name.setStyleSheet("color: gray;")
            name.setTextFormat(Qt.PlainText)
            self._attrs_grid.addWidget(name, row, 0, Qt.AlignTop)
            self._attrs_grid.addWidget(value, row, 1)
        self._attrs_grid.setRowStretch(len(rows), 1)
        self._attrs_scroll.setWidget(container)

    @staticmethod
    def _fact(name: str, text: str) -> tuple[QLabel, QLabel]:
        return QLabel(f"{name}:"), _wrapping(QLabel(text))

    def _users_label(self) -> QLabel:
        hidden = len(self.used_by) - _USERS_SHOWN
        label = QLabel(_links(self.used_by[:_USERS_SHOWN]) + (f" and {hidden} more" if hidden > 0 else ""))
        label.setWordWrap(True)
        label.setToolTip(tooltip("\n".join(self.used_by)))
        label.linkActivated.connect(self.dependency_clicked)
        return label

    def _attribute_rows(self, attributes: dict[str, list]) -> list[tuple[QWidget, QWidget]]:
        return [(self._editable(_AttributeLabel(f"{key}:"), key),
                 self._editable(self._value_label(key, "\n".join(format_value(v) for v in values)), key))
                for key, values in attributes.items()]

    def _value_label(self, key: str, text: str) -> _AttributeLabel:
        if key not in self.links:
            return _wrapping(_AttributeLabel(text))
        label = _AttributeLabel(_links([self.links[key]]))
        label.copied_text = text
        label.linkActivated.connect(self.dependency_clicked)
        return label

    def _editable(self, label: _AttributeLabel, key: str) -> _AttributeLabel:
        owner = self._current_var or ""
        label.edit_requested.connect(lambda: self.edit_attribute.emit(owner, key))
        label.delete_requested.connect(lambda: self.delete_attribute.emit(owner, key))
        return label

    _QUALITY_COLORS = {"ok": "#3aa76d", "warning": "#d18a1f", "error": "#e94560"}

    def update_quality(self, report: QualityReport | TimeReport):
        text, level = quality_summary(report)
        self._quality_line.setText(text)
        self._quality_line.setProperty("level", level)
        self._quality_line.setStyleSheet(f"color: {self._QUALITY_COLORS[level]};")
        self._quality_line.setVisible(True)

    def _on_new_panel(self):
        if self._current_var:
            self.plot_new_panel.emit(self._current_var)

    def _plot_menu(self) -> QMenu:
        menu = self._plot.menu()
        menu.clear()
        name = self._current_var
        menu.addAction("In a new panel", self._on_new_panel)
        for panel in self._panel_names:
            menu.addAction(f"In {panel}", lambda p=panel: self.plot_to_panel.emit(name, p))
        menu.addSeparator()
        menu.addAction("Send to console", lambda: self.send_to_console.emit(name))
        menu.addAction("Export data…", lambda: self.export_data.emit(name))
        return menu

    def _fill_plot_menu(self):
        self._plot_menu()

    def set_panel_names(self, names: list[str]):
        self._panel_names = names

    def set_lint_report(self, report: LintReport | None):
        """None: the file could not be checked."""
        self._lint_report, self._lint_done = report, True
        self._update_lint_display()

    def _on_lint_toggled(self, _checked: bool):
        self._update_lint_display()

    def _shown_issues(self) -> list[LintIssue]:
        """Errors first. Those of the variable; on the page of the file, all of them."""
        if self._lint_report is None:
            return []
        issues = (self._lint_report.issues_for_variable(self._current_var) if self._current_var
                  else self._lint_report.issues)
        severities = list(_SEVERITIES)
        return sorted(issues, key=lambda i: severities.index(i.severity))

    def _update_lint_display(self):
        issues = self._shown_issues()
        is_open = bool(issues) and self._lint_toggle.isChecked()
        self._lint_toggle.setText(self._lint_title(issues))
        self._lint_toggle.setEnabled(bool(issues))
        self._lint_toggle.setVisible(bool(issues) or (self._lint_done and not self._current_var))
        self._lint_tree.setVisible(is_open)
        self._lint_tree.clear()
        items = self._items_by_rule(issues) if self._current_var is None else [self._issue_item(i) for i in issues]
        self._lint_tree.setRootIsDecorated(any(item.childCount() for item in items))
        self._lint_tree.addTopLevelItems(items)

    def _lint_title(self, issues: list[LintIssue]) -> str:
        if self._lint_report is None:
            return "ISTP: not checked (astralint is missing, or could not read the file)"
        if not issues:
            return "✓ ISTP: no problem found"
        counts = ((sum(i.severity == severity for i in issues), noun)
                  for severity, noun in (("ERROR", "error"), ("WARNING", "warning"), ("INFO", "remark")))
        arrow = "▼" if self._lint_toggle.isChecked() else "▶"
        return f"{arrow} ISTP: " + ", ".join(count_of(number, noun) for number, noun in counts if number)

    def _items_by_rule(self, issues: list[LintIssue]) -> list[QTreeWidgetItem]:
        """`issues`, sorted by severity, with one line for a problem many variables share."""
        rules = list(dict.fromkeys((issue.severity, issue.rule) for issue in issues))
        together = sorted(issues, key=lambda issue: rules.index((issue.severity, issue.rule)))
        groups = (list(group) for _, group in groupby(together, key=lambda issue: (issue.severity, issue.rule)))
        return [self._issue_item(group[0]) if len(group) == 1 else self._rule_item(group) for group in groups]

    def _rule_item(self, issues: list[LintIssue]) -> QTreeWidgetItem:
        severity, color = _SEVERITIES[issues[0].severity]
        item = QTreeWidgetItem([f"{severity} · {issues[0].description or issues[0].rule} ({len(issues)})"])
        item.setForeground(0, QColor(color))
        item.setToolTip(0, issues[0].rule)
        item.setData(0, _ISSUE, issues[0])
        for issue in issues:
            child = QTreeWidgetItem([f"{issue.target}: {issue.message}" if issue.target else issue.message])
            child.setToolTip(0, tooltip(f"{issue.message}\n{issue.rule}"))
            child.setData(0, Qt.UserRole, issue.target)
            child.setData(0, _ISSUE, issue)
            item.addChild(child)
        return item

    def _issue_menu(self, item: QTreeWidgetItem) -> QMenu:
        menu, url = QMenu(self), item.data(0, _ISSUE).url
        menu.addAction("Copy", lambda: QGuiApplication.clipboard().setText(_with_children(item)))
        if url.startswith("https://"):
            menu.addAction("Read about this rule", lambda: QDesktopServices.openUrl(QUrl(url)))
        return menu

    def _show_issue_menu(self, pos):
        if (item := self._lint_tree.itemAt(pos)) is not None:
            self._issue_menu(item).exec(self._lint_tree.viewport().mapToGlobal(pos))

    def _issue_item(self, issue: LintIssue) -> QTreeWidgetItem:
        severity, color = _SEVERITIES[issue.severity]
        where = f"{issue.target}: " if issue.target and not self._current_var else ""
        item = QTreeWidgetItem([f"{severity} · {where}{issue.message}"])
        item.setForeground(0, QColor(color))
        item.setToolTip(0, tooltip(f"{issue.message}\n{issue.rule}"))
        item.setData(0, Qt.UserRole, issue.target)
        item.setData(0, _ISSUE, issue)
        return item

    def _on_issue_clicked(self, item: QTreeWidgetItem, _column: int):
        target = item.data(0, Qt.UserRole)
        if target and target != self._current_var:
            self.dependency_clicked.emit(target)
        elif item.childCount():
            item.setExpanded(not item.isExpanded())

    def show_global_attributes(self, attrs: dict, facts: dict[str, str] | None = None):
        self._current_var, self.links, self.used_by = None, {}, []
        self._header.setText("Global attributes")
        self._description.hide()
        self._set_enabled(False)
        self._update_lint_display()
        self._show_rows([self._fact(name, text) for name, text in (facts or {}).items()]
                        + self._attribute_rows(attrs))
