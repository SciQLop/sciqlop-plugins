"""How the values of a variable differ between two files. It reads them all: only when asked."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Mapping, NamedTuple, Optional

import numpy as np
import pycdfpp

from .document import Document, Variable
from .edits import TIME_TYPES, cell_text, datetimes
from .memory import available_memory, memory_problem

_TEXT_TYPES = {pycdfpp.DataType.CDF_CHAR, pycdfpp.DataType.CDF_UCHAR}


@dataclass(frozen=True)
class ValuesDiff:
    summary: str
    same: bool
    old: str = ""  # the value that changed the most, and where
    new: str = ""
    records_only: bool = False  # the common records are identical, but one file has more


class _Matched(NamedTuple):
    """Which records of both files are compared."""
    old: np.ndarray | slice
    new: np.ndarray | slice


def _kind(var: Variable) -> str:
    return "text" if var.type in _TEXT_TYPES else "time" if var.type in TIME_TYPES else "number"


def _read(name: str, var: Variable) -> np.ndarray:
    if problem := memory_problem(name, var, available_memory()):
        raise MemoryError(problem)
    return datetimes(var.values) if var.type in TIME_TYPES else var.values


def _times(doc: Document, name: str) -> Optional[np.ndarray]:
    attribute = doc[name].attributes.get("DEPEND_0")
    time = str(attribute.value) if attribute is not None else name
    if time not in doc or doc[time].type not in TIME_TYPES or doc[time].shape[0] != doc[name].shape[0]:
        return None
    return _read(time, doc[time]).reshape(-1)


def _match(old: Optional[np.ndarray], new: Optional[np.ndarray], counts: tuple[int, int]) -> Optional[_Matched]:
    """By time when both files have one time per record, else by position. None: neither is possible."""
    by_position = _Matched(slice(None), slice(None)) if counts[0] == counts[1] else None
    if old is None or new is None or (by_position and np.array_equal(old, new)):
        return by_position
    if len(old) != counts[0] or len(new) != counts[1]:
        return by_position
    if len(np.unique(old)) != len(old) or len(np.unique(new)) != len(new):
        return by_position
    common, in_old, in_new = np.intersect1d(old, new, assume_unique=True, return_indices=True)
    return _Matched(in_old, in_new) if common.size else by_position


def _is_missing(values: np.ndarray) -> np.ndarray:
    if values.dtype.kind == "M":
        return np.isnat(values)
    return np.isnan(values) if values.dtype.kind == "f" else np.zeros(values.shape, dtype=bool)


def _size_of_change(old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """A value that appears or disappears is the largest change. Text only differs or not."""
    if old.dtype.kind not in "iufM" or new.dtype.kind not in "iufM":
        return np.ones(old.shape)
    if old.dtype.kind == "M":
        return np.abs((old - new) / np.timedelta64(1, "ns"))
    change = np.abs(old.astype(np.float64) - new.astype(np.float64))
    return np.where(np.isnan(change), np.inf, change)


def _where(record: int, index: tuple, times: Optional[np.ndarray]) -> str:
    place = f"at record {record}" if times is None else f"at {times[record].astype('datetime64[ms]')}"
    return f"{place}, [{', '.join(map(str, index))}]" if index else place


def _changes(old: np.ndarray, new: np.ndarray) -> np.ndarray:
    return (old != new) & ~(_is_missing(old) & _is_missing(new))


def _only_in(counts: tuple[int, int], common: int) -> str:
    return "".join(f", {count - common} only in the {file}"
                   for count, file in zip(counts, ("first file", "second")) if count > common)


def _summary(differing: int, common: int, counts: tuple[int, int]) -> str:
    only = _only_in(counts, common)
    if not differing:
        return f"the {common} common records are identical{only}" if only else "identical"
    return f"{differing} of {common} {'common ' if only else ''}records differ{only}"


def _dimensions(values: np.ndarray) -> str:
    return "×".join(map(str, values.shape[1:])) or "1"


def compare_variable(old: Document, old_name: str, new: Document, new_name: str) -> ValuesDiff:
    a, b = old[old_name], new[new_name]
    if _kind(a) != _kind(b):
        return ValuesDiff(f"not comparable: {a.type.name} and {b.type.name}", False)
    old_values, new_values = _read(old_name, a), _read(new_name, b)
    if old_values.shape[1:] != new_values.shape[1:]:
        return ValuesDiff(f"not comparable: records of {_dimensions(old_values)} and {_dimensions(new_values)} values",
                          False)
    counts = len(old_values), len(new_values)
    times = _times(old, old_name) if _kind(a) != "time" or counts[0] != counts[1] else None
    matched = _match(times, _times(new, new_name) if times is not None else None, counts)
    if matched is None:
        return ValuesDiff(f"not the same number of records: {counts[0]} and {counts[1]}", False)
    return _compare_records(old_values, new_values, matched, times)


def _compare_records(old_values: np.ndarray, new_values: np.ndarray, matched: _Matched,
                     times: Optional[np.ndarray]) -> ValuesDiff:
    old, new = old_values[matched.old], new_values[matched.new]
    changes = _changes(old, new)
    differing = int(np.count_nonzero(changes.reshape(len(changes), -1).any(axis=1))) if changes.size else 0
    counts = len(old_values), len(new_values)
    summary = _summary(differing, len(old), counts)
    if not differing:
        same = summary == "identical"
        return ValuesDiff(summary, same, records_only=not same)
    record, *index = np.unravel_index(np.argmax(np.where(changes, _size_of_change(old, new), -1.0)), changes.shape)
    place = _where(int(record), tuple(index), times[matched.old] if times is not None else None)
    cell = (record, *index)
    return ValuesDiff(summary, False, f"{cell_text(old[cell])} {place}", f"{cell_text(new[cell])} {place}")


def compare_all(old: Document, new: Document, names: Mapping[str, str],
                cancelled: Callable[[], bool] = lambda: False) -> dict[str, ValuesDiff]:
    """`names`: of each variable in `old`, and in `new`."""
    results = {}
    for old_name, new_name in names.items():
        if cancelled():
            break
        try:
            results[old_name] = compare_variable(old, old_name, new, new_name)
        except Exception as e:  # one unreadable variable doesn't hide the others
            results[old_name] = ValuesDiff(f"not compared: {e}", False)
    return results
