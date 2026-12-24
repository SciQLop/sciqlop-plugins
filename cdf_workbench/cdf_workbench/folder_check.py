"""Check many files, each read in another process: SciQLop goes on, and survives a file that crashes a library."""
from __future__ import annotations
import json
import os
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QObject, QProcess, Qt, Signal

from .lint import LintIssue

_SCRIPT = str(Path(__file__).with_name("check_files.py"))
_WORKERS = max(1, min(4, (os.cpu_count() or 1) // 2))
_SEVERITY_ORDER = {"ERROR": 0, "WARNING": 1, "INFO": 2}


@dataclass(frozen=True)
class FoundFile:
    path: str
    name: str  # from the folder
    size: int
    modified: int  # ns


@dataclass(frozen=True)
class FileResult:
    issues: tuple[LintIssue, ...] = ()
    istp_checked: bool = True
    error: str = ""  # why it can't be read

    def count(self, severity: str) -> int:
        return sum(issue.severity == severity for issue in self.issues)

    @property
    def problems(self) -> tuple[LintIssue, ...]:
        return (LintIssue("ERROR", self.error, "", ""),) if self.error else self.issues


@dataclass(frozen=True)
class ProblemGroup:
    issue: LintIssue  # of the first file
    files: tuple[str, ...]


def cdf_files(folder: str, subfolders: bool, cancelled: Callable[[], bool] = lambda: False) -> list[FoundFile]:
    """Names, sizes and dates only: no file is opened. Hidden files are often still being written."""
    found = []
    for parent, folders, names in os.walk(folder):
        if cancelled():
            return []
        if not subfolders:
            folders.clear()
        found += [file for name in names if name.lower().endswith(".cdf") and not name.startswith(".")
                  and (file := _found(folder, os.path.join(parent, name))) is not None]
    return sorted(found, key=lambda file: file.name)


def _found(folder: str, path: str) -> Optional[FoundFile]:
    try:
        stat = os.stat(path)
    except OSError:  # gone meanwhile, or a dangling link
        return None
    return FoundFile(path, os.path.relpath(path, folder), stat.st_size, stat.st_mtime_ns)


def group_problems(results: dict[str, FileResult]) -> list[ProblemGroup]:
    """A pipeline makes the same mistake in all its files. The worst and most common come first."""
    files: dict[tuple, dict[str, None]] = {}
    first: dict[tuple, LintIssue] = {}
    for path, result in results.items():
        for issue in result.problems:
            key = (issue.severity, issue.rule, issue.target, issue.message)
            files.setdefault(key, {})[path] = None
            first.setdefault(key, issue)
    groups = [ProblemGroup(first[key], tuple(paths)) for key, paths in files.items()]
    return sorted(groups, key=lambda g: (_SEVERITY_ORDER.get(g.issue.severity, 3), -len(g.files)))


def _parse(line: bytes) -> Optional[FileResult]:
    """None for anything a library printed."""
    try:
        found = json.loads(line)
        return FileResult(tuple(LintIssue(**i) for i in found["issues"]), found["istp_checked"], found["error"])
    except (ValueError, TypeError, KeyError):
        return None


class _Reader(QObject):
    """One process, given one file at a time: when it dies, the file to blame is known."""
    reading = Signal(str)
    checked = Signal(str, object)
    idle = Signal()

    def __init__(self, command: list[str], todo: deque, parent: QObject):
        super().__init__(parent)
        self._command, self._todo = command, todo
        self.process: Optional[QProcess] = None
        self.path: Optional[str] = None

    def next(self) -> None:
        if not self._todo:
            self.stop()
            self.idle.emit()
            return
        self.path = self._todo.popleft()
        if self.process is None:
            self._start()
        self.process.write(json.dumps(self.path).encode() + b"\n")
        self.reading.emit(self.path)

    def _start(self) -> None:
        self.process = process = QProcess(self)
        process.setStandardErrorFile(QProcess.nullDevice())
        # Bound methods, not lambdas holding `process`: Python would free it while Qt destroys it.
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._on_ended)
        process.errorOccurred.connect(self._on_error, Qt.QueuedConnection)
        process.start(self._command[0], self._command[1:])

    def _read(self) -> None:
        while self.process is not None and self.process.canReadLine():
            result = _parse(bytes(self.process.readLine()))
            if result is not None and self.path is not None:
                self._deliver(result)

    def _on_error(self, error) -> None:
        if error == QProcess.FailedToStart:  # `finished` is not emitted then
            self._on_ended()

    def _on_ended(self, *_) -> None:
        self._read()
        self._forget_process()
        if self.path is not None:
            self._deliver(FileResult(error="The program reading this file stopped unexpectedly", istp_checked=False))

    def _deliver(self, result: FileResult) -> None:
        path, self.path = self.path, None
        self.checked.emit(path, result)
        self.next()

    def _forget_process(self) -> None:
        process, self.process = self.process, None
        if process is None:
            return
        process.readyReadStandardOutput.disconnect(self._read)
        process.finished.disconnect(self._on_ended)
        process.errorOccurred.disconnect(self._on_error)
        if process.state() != QProcess.NotRunning:
            process.kill()
            process.waitForFinished(1000)
        process.deleteLater()

    def stop(self) -> None:
        self.path = None
        self._forget_process()


class FolderChecker(QObject):
    reading = Signal(str)
    checked = Signal(str, object)  # path, FileResult
    finished = Signal()  # not after stop()

    def __init__(self, parent=None, script: str = _SCRIPT, program: str = sys.executable, workers: int = _WORKERS):
        super().__init__(parent)
        self._command = [program, "-I", script]
        self._workers = workers
        self._todo: deque[str] = deque()
        self._readers: list[_Reader] = []

    @property
    def is_running(self) -> bool:
        return bool(self._readers)

    def processes(self) -> list[QProcess]:
        return [reader.process for reader in self._readers if reader.process is not None]

    def start(self, paths: Iterable[str]) -> None:
        self.stop()
        self._todo.extend(paths)
        self._readers = [self._reader() for _ in range(min(self._workers, len(self._todo)))]
        for reader in self._readers:
            reader.next()

    def _reader(self) -> _Reader:
        reader = _Reader(self._command, self._todo, self)
        reader.reading.connect(self.reading)
        reader.checked.connect(self.checked)
        reader.idle.connect(self._on_idle)
        return reader

    def _on_idle(self) -> None:
        if self._readers and not self._todo and all(reader.path is None for reader in self._readers):
            self.stop()
            self.finished.emit()

    def stop(self) -> None:
        self._todo.clear()
        readers, self._readers = self._readers, []
        for reader in readers:
            reader.stop()
            reader.deleteLater()
