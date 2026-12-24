from __future__ import annotations
from dataclasses import dataclass
from typing import Optional, Union
import numpy as np


@dataclass(frozen=True)
class QualityReport:
    fill_percentage: float
    out_of_range_percentage: float
    epoch_gaps: int
    total_points: int

    @property
    def valid_percentage(self) -> float:
        bad = self.fill_percentage + self.out_of_range_percentage
        return max(0.0, 100.0 - bad)


def fill_mask(values: np.ndarray, fill_value) -> np.ndarray:
    """Where values equal FILLVAL, compared in the data's own type: a float32 file stores
    -1e31 as -9.9999998e30. A FILLVAL that type can't hold (NaN for integers, 1e300 for
    float32) matches nothing. A NaN FILLVAL matches NaN values."""
    if fill_value is None:
        return np.zeros(values.shape, dtype=bool)
    fill = np.float64(fill_value)
    if np.isnan(fill):
        return np.isnan(values) if values.dtype.kind == "f" else np.zeros(values.shape, dtype=bool)
    with np.errstate(over="ignore", invalid="ignore"):
        typed = fill.astype(values.dtype)
    if values.dtype.kind == "f":
        holds = bool(np.isfinite(typed)) == bool(np.isfinite(fill))
    else:
        holds = bool(np.isfinite(fill)) and float(typed) == float(fill)
    return values == typed if holds else np.zeros(values.shape, dtype=bool)


Limit = Optional[Union[float, tuple]]  # one value, or one per component


def _broadcast_limit(limit: Limit, shape: tuple, loosest):
    """Along DEPEND_1. Limits that fit no dimension are reduced to the loosest one."""
    if np.ndim(limit) == 0:
        return limit
    if len(shape) > 1 and shape[1] == len(limit):
        return np.reshape(limit, (-1,) + (1,) * (len(shape) - 2))
    return loosest(limit)


def invalid_masks(values: np.ndarray, fill_value, valid_min: Limit, valid_max: Limit) -> tuple[np.ndarray, np.ndarray]:
    """Where values are missing (FILLVAL or NaN), and where they are present but out of range."""
    missing = fill_mask(values, fill_value)
    if values.dtype.kind == "f":
        missing = missing | np.isnan(values)
    out_of_range = np.zeros(values.shape, dtype=bool)
    if valid_min is not None:
        out_of_range |= values < _broadcast_limit(valid_min, values.shape, min)
    if valid_max is not None:
        out_of_range |= values > _broadcast_limit(valid_max, values.shape, max)
    return missing, out_of_range & ~missing


def analyze_quality(
    values: np.ndarray,
    epochs: np.ndarray | None = None,
    fill_value: float | None = None,
    valid_min: Limit = None,
    valid_max: Limit = None,
) -> QualityReport:
    total = values.size
    if total == 0:
        return QualityReport(0.0, 0.0, 0, 0)

    missing, out_of_range = invalid_masks(values, fill_value, valid_min, valid_max)

    gap_count = _count_epoch_gaps(epochs) if epochs is not None else 0

    return QualityReport(
        fill_percentage=100.0 * np.count_nonzero(missing) / total,
        out_of_range_percentage=100.0 * np.count_nonzero(out_of_range) / total,
        epoch_gaps=gap_count,
        total_points=total,
    )


def _count_epoch_gaps(epochs: np.ndarray) -> int:
    if len(epochs) < 3:
        return 0
    diffs = np.diff(epochs.astype("int64"))
    median_diff = np.median(diffs)
    if median_diff == 0:
        return 0
    # A gap is any interval > 3x the median cadence
    return int(np.sum(diffs > 3 * median_diff))


# A missing time is stored as year 0, 1707 or 9999, according to its type.
_PLAUSIBLE_TIMES = np.datetime64("1950-01-01"), np.datetime64("2100-01-01")


def plausible(times: np.ndarray) -> np.ndarray:
    return (times > _PLAUSIBLE_TIMES[0]) & (times < _PLAUSIBLE_TIMES[1])


@dataclass(frozen=True)
class TimeReport:
    total: int
    step: Optional[float]  # seconds between most records; None with less than two times
    problems: dict[str, np.ndarray]  # "missing", "gap", "repeated", "backwards" -> records


def analyze_times(times: np.ndarray) -> TimeReport:
    """A gap is a step over 3 times the usual one, as in analyze_quality."""
    ok = plausible(times)
    records = np.flatnonzero(ok)
    steps = np.diff(times[ok].astype("datetime64[ns]").astype(np.int64))
    usual = float(np.median(steps)) if steps.size else None
    found = {"missing": np.flatnonzero(~ok),
             "gap": records[1:][steps > 3 * usual] if usual and steps.size > 1 else np.array([], dtype=int),
             "repeated": records[1:][steps == 0],
             "backwards": records[1:][steps < 0]}
    return TimeReport(len(times), None if usual is None else usual / 1e9,
                      {name: where for name, where in found.items() if where.size})
