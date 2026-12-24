"""How a variable and its quality are summarised: the tree row and the inspector's quality line."""
from __future__ import annotations
from html import escape
from os.path import commonprefix
from typing import Optional

import pycdfpp
from PySide6.QtGui import Qt

from .quality import QualityReport, TimeReport
from .tree_model import VariableInfo

_TEXT = {pycdfpp.DataType.CDF_CHAR, pycdfpp.DataType.CDF_UCHAR}
_ERROR_BELOW = 50.0


def _dimensions(info: VariableInfo) -> tuple:
    """A text variable's string length is not a dimension."""
    return tuple(info.shape[:-1] if info.cdf_type in _TEXT else info.shape)


def row_label(info: VariableInfo) -> str:
    """e.g. "991×3", or "NRV 32" for one record of 32 values that holds for the whole file."""
    dims = _dimensions(info)
    if info.is_nrv:
        return " ".join(part for part in ("NRV", "×".join(map(str, dims[1:]))) if part)
    return "×".join(map(str, dims))


def _pct(value: float) -> str:
    return f"{round(value, 1):g}%"


def _is_complete(valid_pct: float) -> bool:
    return round(valid_pct) >= 100


def quality_badge(valid_pct: float) -> Optional[tuple[str, str]]:
    """(text, level) for the tree, or None when nothing is missing: a 100% badge on every row is noise."""
    if _is_complete(valid_pct):
        return None
    return f"{valid_pct:.0f}%", "warning" if valid_pct > _ERROR_BELOW else "error"


def badge_of(report: QualityReport | TimeReport) -> Optional[tuple[str, str]]:
    if isinstance(report, TimeReport):
        return ("time", "error") if set(report.problems) - {"gap"} else None
    return quality_badge(report.valid_percentage)


def time_problems(report: TimeReport) -> list[str]:
    """e.g. ["2 gaps", "1 backwards"]."""
    return [count_of(len(records), name) if name == "gap" else f"{len(records)} {name}"
            for name, records in report.problems.items()]


def _time_summary(report: TimeReport) -> tuple[str, str]:
    step = "" if report.step is None else f", usually every {report.step:.10g} s"
    text = " · ".join([count_of(report.total, "time") + step, *time_problems(report)])
    if not report.problems:
        return f"✓ {text}", "ok"
    return text, "warning" if badge_of(report) is None else "error"


def quality_summary(report: QualityReport | TimeReport) -> tuple[str, str]:
    """One line for the inspector, and its level: "ok", "warning" or "error"."""
    if isinstance(report, TimeReport):
        return _time_summary(report)
    valid = report.valid_percentage
    level = ("error" if valid <= _ERROR_BELOW
             else "ok" if _is_complete(valid) and report.epoch_gaps == 0 else "warning")
    text = (f"{_pct(valid)} valid · {_pct(report.fill_percentage)} fill · "
            f"{_pct(report.out_of_range_percentage)} out of range · {count_of(report.epoch_gaps, 'gap')}")
    return ("✓ " + text if level == "ok" else text), level


def common_prefix(names: list[str]) -> str:
    """The prefix every name shares, up to its last underscore: drawn dimmed so the rest stands out."""
    if len(names) < 2:
        return ""
    prefix = commonprefix(names)
    return prefix[:prefix.rfind("_") + 1]


def fitted_name(name: str, prefix: str, width: int, measure) -> tuple[str, str]:
    """(dimmed start, rest) of a name. In a narrow list, what all names share gives way first."""
    if not prefix or not name.startswith(prefix):
        return "", name
    return (prefix if measure(name) <= width else "…"), name[len(prefix):]


def tooltip(text: str) -> str:
    """Qt guesses that a tooltip is HTML: markup found in a file must be shown, not run."""
    return escape(text).replace("\n", "<br>") if Qt.mightBeRichText(text) else text


def compression_name(compression: str) -> str:
    """"CompressionType.gzip_compression" is gzip."""
    name = compression.rpartition(".")[2].removesuffix("_compression")
    return "none" if name == "no" else name


def records_summary(info: VariableInfo) -> str:
    """e.g. "78 records × 140 × 140 · nT"."""
    dims = _dimensions(info)
    size = " × ".join([count_of(dims[0] if dims else 0, "record"), *(str(d) for d in dims[1:])])
    return " · ".join(part for part in (size, info.units.strip()) if part)


def count_of(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"
