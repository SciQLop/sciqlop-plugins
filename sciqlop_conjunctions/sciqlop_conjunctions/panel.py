"""The Conjunctions dock: fill the form, look at the events, save them."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QScrollArea, QSplitter, QVBoxLayout,
                               QWidget)

from .api import ConjunctionsApi
from .background import Task
from .examples import Example, examples
from .form import SearchForm
from .history import History, Remembered
from .model import ConjunctionError, InvalidSearch, Search, SearchResult
from .presentation import search_text, summary
from .results import ResultsView

log = logging.getLogger(__name__)


def _found(api: ConjunctionsApi, search: Search, measured_wind: bool, task: Task) -> SearchResult:
    result = api.find(search, progress=task.progress, cancel=task.abandoned)
    return api.with_measured_wind(result, cancel=task.abandoned) if measured_wind else result


class ConjunctionsPanel(QWidget):
    def __init__(self, api: ConjunctionsApi, history: Optional[History] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Conjunctions")
        self._api = api
        self._history = history or History()
        self._task: Optional[Task] = None
        self._has_bodies = False
        self.form = SearchForm(api.conditions)
        self.form.message.connect(self._say)
        self.recent = QPushButton("Recent searches")
        self.recent.setMenu(QMenu(self.recent))
        self.recent.menu().aboutToShow.connect(self._fill_recent)
        self.recent.setEnabled(bool(self._history.all()))
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setAccessibleName("Message")
        self.retry_button = QPushButton("Try again")
        self.retry_button.clicked.connect(self._reload_bodies)
        self.find_button = QPushButton("Find conjunctions")
        self.find_button.setDefault(True)
        self.find_button.clicked.connect(self._find)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("Search progress")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._cancel)
        self.results = ResultsView()
        self.results.tried.connect(self._try)
        self._lay_out()
        self._say("")
        self.retry_button.hide()
        self._show_searching(False)

    def _lay_out(self) -> None:
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(self.form)
        running = QHBoxLayout()
        running.addWidget(self.progress, 1)
        running.addWidget(self.cancel_button)
        left = QWidget()
        left.setMinimumWidth(380)
        layout = QVBoxLayout(left)
        layout.addWidget(self.recent)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.message)
        layout.addWidget(self.retry_button)
        layout.addWidget(self.find_button)
        layout.addLayout(running)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.results)
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        split.setSizes([380, 900])
        QVBoxLayout(self).addWidget(split)

    @property
    def searching(self) -> bool:
        return self._task is not None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._has_bodies:
            self._load_bodies()

    def _load_bodies(self) -> None:
        try:
            self.form.set_bodies(self._api.bodies())
        except ConjunctionError as e:
            self._say(str(e))
            self.retry_button.show()
            return
        self._has_bodies = True
        self.retry_button.hide()
        self._say("")
        self.results.offer(examples(datetime.now(timezone.utc)))
        for last in self._history.all()[:1]:
            self._show_again(last)

    def _fill_recent(self) -> None:
        self.recent.menu().clear()
        conditions = {c.id: c for c in self._api.conditions()}
        for asked in self._history.all():
            action = self.recent.menu().addAction(search_text(asked.search, conditions))
            action.triggered.connect(lambda _=False, asked=asked: self._show_again(asked))

    def _show_again(self, asked: Remembered) -> None:
        self.form.measured_wind.setChecked(asked.measured_wind)
        self.form.show_search(asked.search)

    def _try(self, example: Example) -> None:
        if not self.searching:
            self._show_again(Remembered(search=example.search, measured_wind=example.measured_wind))
            self._find()

    def _remember(self, search: Search) -> None:
        self._history.remember(Remembered(search=search, measured_wind=self.form.measured_wind.isChecked()))
        self.recent.setEnabled(True)

    def _reload_bodies(self) -> None:
        self.retry_button.setEnabled(False)
        self._say("Asking 3DView…")
        task = Task(self).start(self._api.reload_bodies)
        task.succeeded.connect(self._on_reloaded)
        task.failed.connect(self._on_reloaded)

    def _on_reloaded(self, _) -> None:
        self.retry_button.setEnabled(True)
        self._load_bodies()

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def _show_searching(self, searching: bool) -> None:
        shown, hidden = (self.cancel_button, self.find_button) if searching else (self.find_button, self.cancel_button)
        had_focus = hidden.hasFocus()
        shown.show()
        self.progress.setVisible(searching)
        if had_focus:
            shown.setFocus()
        hidden.hide()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

    def _find(self) -> None:
        try:
            search = self.form.search()
        except InvalidSearch as e:
            self._say(str(e))
            return
        self._say("")
        self._remember(search)
        self._show_searching(True)
        self._task = task = Task(self)
        task.progressed.connect(self._on_progress)
        task.succeeded.connect(self._on_found)
        task.failed.connect(self._on_failed)
        task.start(_found, self._api, search, self.form.measured_wind.isChecked(), task)

    def _cancel(self) -> None:
        self._task.abandon()
        self._end()

    def _end(self) -> None:
        self._task = None
        self._say("")
        self._show_searching(False)

    def _on_progress(self, fraction: float) -> None:
        self.progress.setValue(round(100 * fraction))
        if fraction >= 1 and self.form.measured_wind.isChecked():
            self._say("Looking up the measured solar wind…")
            self.progress.setRange(0, 0)  # busy: nothing tells how long it takes

    def _on_found(self, result: SearchResult) -> None:
        self._end()
        try:
            self.results.show_result(result, {c.id: c for c in self._api.conditions()})
        except Exception as e:  # a contributed condition can give anything
            log.exception("could not show the result")
            self._say(f"{summary(result)} found, but they could not be shown: {e!r}")

    def _on_failed(self, error: Exception) -> None:
        self._end()
        self._say(str(error) if isinstance(error, ConjunctionError) else f"The search failed: {error!r}")
