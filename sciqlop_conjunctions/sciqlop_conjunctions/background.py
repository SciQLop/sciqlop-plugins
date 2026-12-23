"""Runs a function in a thread and brings its outcome back to the GUI thread."""
from __future__ import annotations

import threading
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Signal, Slot


class _Messenger(QObject):
    finished = Signal(object, object)
    progressed = Signal(float)


class Task(QObject):
    """One call. Its signals come on the GUI thread, and none comes once it is abandoned or deleted."""
    succeeded = Signal(object)
    failed = Signal(object)
    progressed = Signal(float)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._stop = threading.Event()
        self.destroyed.connect(self._stop.set)

    def start(self, function: Callable[..., Any], *args, **kwargs) -> Task:
        messenger = _Messenger()  # has no parent: the thread keeps it alive, even when the panel is gone
        messenger.finished.connect(self._on_finished)
        messenger.progressed.connect(self._on_progress)

        def run() -> None:
            try:
                outcome = function(*args, **kwargs), None
            except Exception as e:
                outcome = None, e
            messenger.finished.emit(*outcome)

        self._report = messenger.progressed.emit
        threading.Thread(target=run, daemon=True).start()
        return self

    def progress(self, fraction: float) -> None:
        self._report(fraction)

    def abandon(self) -> None:
        self._stop.set()

    def abandoned(self) -> bool:
        return self._stop.is_set()

    @Slot(float)
    def _on_progress(self, fraction: float) -> None:
        if not self._stop.is_set():
            self.progressed.emit(fraction)

    @Slot(object, object)
    def _on_finished(self, value: Any, error: Optional[Exception]) -> None:
        if not self._stop.is_set():
            self.succeeded.emit(value) if error is None else self.failed.emit(error)
        self.deleteLater()
