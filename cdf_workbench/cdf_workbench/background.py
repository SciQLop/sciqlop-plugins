"""Compute off the GUI thread, and deliver only the result asked for last."""
from __future__ import annotations
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    done = Signal(int, object, object)  # generation, result, exception or None


class _Task(QRunnable):
    def __init__(self, generation: int, compute: Callable[[], Any], signals: _Signals):
        super().__init__()
        self._generation, self._compute, self._signals = generation, compute, signals

    def run(self):
        try:
            result, error = self._compute(), None
        except Exception as e:
            result, error = None, e
        try:
            self._signals.done.emit(self._generation, result, error)
        except RuntimeError:  # the view was closed meanwhile
            pass


class LatestOnly(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._generation = 0
        self._deliver: Callable = lambda result, error: None
        self._signals = _Signals(self)
        self._signals.done.connect(self._on_done)

    def cancel(self) -> None:
        """A computation can't be interrupted; its result is dropped."""
        self._generation += 1

    def run(self, compute: Callable[[], Any], deliver: Callable[[Any, Any], None]) -> None:
        """`deliver(result, error)` is called on the GUI thread."""
        self.cancel()
        self._deliver = deliver
        QThreadPool.globalInstance().start(_Task(self._generation, compute, self._signals))

    def _on_done(self, generation: int, result, error) -> None:
        if generation == self._generation:
            self._deliver(result, error)
