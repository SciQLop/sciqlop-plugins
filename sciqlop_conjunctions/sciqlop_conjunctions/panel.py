"""The Conjunctions dock: fill the form, look at the events, save them."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import partial
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QScrollArea, QSplitter, QVBoxLayout,
                               QWidget)

from . import catalog
from .api import ConjunctionsApi
from .background import Task
from .chooser import CatalogChooser
from .examples import Example, examples
from .form import OTHER_LIST, Coverage, SearchForm
from .history import History, Remembered, SavedCatalogs
from .model import ConjunctionError, InvalidSearch, Search, SearchResult
from .presentation import search_text, summary
from .results import ResultsView, wind_was_looked_up

log = logging.getLogger(__name__)


def _with_wind(api: ConjunctionsApi, result: SearchResult, progress: Callable[[float], None],
               cancel: Callable[[], bool]) -> SearchResult:
    return api.with_measured_wind(result, cancel=cancel)  # nothing tells how long it takes


def _cme_lists(api: ConjunctionsApi, bodies: list[str], chosen: dict[str, str], progress: Callable[[float], None],
               cancel: Callable[[], bool]) -> Coverage:
    return api.cme_lists(bodies, chosen)


class ConjunctionsPanel(QWidget):
    def __init__(self, api: ConjunctionsApi, history: Optional[History] = None, saved: Optional[SavedCatalogs] = None,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Conjunctions")
        self._api = api
        self._history = history or History()
        self._saved = saved or SavedCatalogs()
        self._task: Optional[Task] = None
        self._has_bodies = False
        self.form = SearchForm(api.conditions)
        self.form.message.connect(self._say)
        self.recent = QPushButton("Recent searches")
        self.recent.setMenu(QMenu(self.recent))
        self.recent.menu().aboutToShow.connect(self._fill_recent)
        self.recent.setEnabled(bool(self._history.all()))
        self.open = QPushButton("Open a catalog")
        self.open.setToolTip("Shows the events of a catalog saved from here, with the search that found them")
        self.open.setMenu(QMenu(self.open))
        self.open.menu().aboutToShow.connect(self._fill_open)
        self.chooser: Optional[CatalogChooser] = None
        self.message = QLabel(textFormat=Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.setAccessibleName("Message")
        self.retry_button = QPushButton("Try again")
        self.retry_button.clicked.connect(self._reload_bodies)
        self.find_button = QPushButton("Find conjunctions")
        self.find_button.setDefault(True)
        self.find_button.clicked.connect(self._find)
        self.same_cme_button = QPushButton("Find the same CMEs")
        self.same_cme_button.setToolTip("Every CME seen by the reference and by a partner, from lists of CMEs. Uses your partners and dates; "
                                        "without partners, all the spacecraft that have a list.")
        self.same_cme_button.clicked.connect(lambda: self._find_same_cme())
        self.other_list_button = QPushButton(OTHER_LIST)
        self.other_list_button.setToolTip("Find the same CMEs with a catalog of your choice for those seen by the reference.")
        self.other_list_button.clicked.connect(self._choose_reference_list)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("Search progress")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._cancel)
        self.results = ResultsView()
        self.results.tried.connect(self._try)
        self.results.look_up_wind.clicked.connect(self._look_up_wind)
        self.results.save_bar.saved.connect(self._saved.remember)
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
        again = QHBoxLayout()
        again.addWidget(self.recent, 1)
        again.addWidget(self.open, 1)
        layout.addLayout(again)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.message)
        layout.addWidget(self.retry_button)
        layout.addWidget(self.find_button)
        same_cme = QHBoxLayout()
        same_cme.addWidget(self.same_cme_button, 1)
        same_cme.addWidget(self.other_list_button, 1)
        layout.addLayout(same_cme)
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
        except Exception as e:  # with no list, every name would be refused
            log.exception("could not list the spacecraft")
            self._say(str(e) if isinstance(e, ConjunctionError) else f"The list of spacecraft could not be loaded: {e}")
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

    def _fill_open(self) -> None:
        menu, listed = self.open.menu(), catalog.paths()
        menu.clear()
        for path in (p for p in self._saved.all() if catalog.among(p, listed)):
            menu.addAction(catalog.shown(path)).triggered.connect(lambda _=False, path=path: self.open_catalog(path))
        menu.addSeparator()
        menu.addAction("Another catalog…").triggered.connect(self._choose_catalog)

    def _choose_catalog(self) -> None:
        self.chooser = CatalogChooser(catalog.paths(), title="Open a catalog", verb="Open", parent=self,
                                      hint="A catalog saved from this panel, by you or by a colleague.")
        self.chooser.chosen.connect(self.open_catalog)
        self.chooser.open()

    def open_catalog(self, path: str) -> None:
        """Shows the events of a catalog, and fills the form with the search that found them."""
        if self.searching:
            return
        self._say("Opening the catalog…")
        self._run(partial(self._on_opened, path), self._api.load, path)

    def _on_opened(self, path: str, result: SearchResult) -> None:
        self._end()
        self._show_again(Remembered(search=result.search, measured_wind=wind_was_looked_up(result)))
        self._show_result(result, path)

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
        self.same_cme_button.setVisible(not searching)
        self.other_list_button.setVisible(not searching)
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
        self._run(self._on_found, self._api.find, search)

    def _choose_reference_list(self) -> None:
        try:
            reference = self.form.known_reference()
        except InvalidSearch as e:
            self._say(str(e))
            return
        self.chooser = CatalogChooser(catalog.paths(), title=f"CMEs seen by {reference}", verb="Find the same CMEs", parent=self,
                                      hint="A catalog with the start and the stop of each CME. If it mixes spacecraft, their names must be "
                                           "in an attribute named spacecraft.")
        self.chooser.chosen.connect(self._find_same_cme)
        self.chooser.open()

    def _find_same_cme(self, path: Optional[str] = None) -> None:
        """With the list of the reference in `path`, or the one already chosen, or the usual one."""
        try:
            reference, partners, chosen = self.form.same_cme_lists()
        except InvalidSearch as e:
            self._say(str(e))
            return
        chosen |= {reference: path} if path else {}
        self._run(partial(self._on_lists, reference, path), _cme_lists, self._api, [reference, *partners], chosen)
        self.progress.setRange(0, 0)  # busy
        self._say("Reading the lists of CMEs. The first time, they are downloaded.")

    def _on_lists(self, reference: str, path: Optional[str], covered: Coverage) -> None:
        self._end()
        try:
            self.form.show_same_cme(reference, path, covered)
        except InvalidSearch as e:
            self._say(str(e))
            return
        self._find()

    def _look_up_wind(self) -> None:
        """For the events that are shown: they can be used in the meantime, and stay if it fails or is skipped."""
        if self.searching:
            return
        self._run(self._on_measured, _with_wind, self._api, self.results.result, failed=self._on_not_measured)
        self.results.look_up_wind.hide()
        self.cancel_button.setText("Skip")
        self.progress.setRange(0, 0)  # busy
        self._say("Looking up the measured solar wind. The events can already be used.")

    def _run(self, then: Callable[[SearchResult], None], function: Callable[..., SearchResult], *args,
             failed: Optional[Callable[[Exception], None]] = None) -> None:
        """In a thread, that can be cancelled and tells its progress."""
        self._show_searching(True)
        self._task = task = Task(self)
        task.progressed.connect(self._on_progress)
        task.succeeded.connect(then)
        task.failed.connect(failed or self._on_failed)
        task.start(function, *args, progress=task.progress, cancel=task.abandoned)

    def _cancel(self) -> None:
        self._task.abandon()
        self._end()

    def _end(self) -> None:
        self._task = None
        self._say("")
        self._show_searching(False)
        self.cancel_button.setText("Cancel")
        self.results.offer_wind()

    def _on_progress(self, fraction: float) -> None:
        self.progress.setValue(round(100 * fraction))

    def _on_found(self, result: SearchResult) -> None:
        self._end()
        if self._show_result(result) and result.events and self.form.measured_wind.isChecked():
            self._look_up_wind()

    def _on_measured(self, result: SearchResult) -> None:
        self._end()
        self.results.complete(result)

    def _on_not_measured(self, error: Exception) -> None:
        self._end()
        self._say(f"The events are all there, but the measured wind could not be looked up: {error}")

    def _show_result(self, result: SearchResult, opened: Optional[str] = None) -> bool:
        """Whether it could be shown."""
        try:
            self.results.show_result(result, {c.id: c for c in self._api.conditions()}, opened)
            return True
        except Exception as e:  # a contributed condition can give anything
            log.exception("could not show the result")
            self._say(f"{summary(result)} found, but they could not be shown: {e!r}")
            return False

    def _on_failed(self, error: Exception) -> None:
        self._end()
        self._say(str(error) if isinstance(error, ConjunctionError) else f"The search failed: {error!r}")
