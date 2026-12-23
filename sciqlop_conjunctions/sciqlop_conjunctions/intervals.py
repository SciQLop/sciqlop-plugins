"""Interval algebra: from a number sampled in time to the intervals where it is within a limit.

Lists of spans are sorted and don't overlap, both as inputs and outputs.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Span:
    start: float
    stop: float
    cut_start: bool = False  # cut by the window or by missing data: it may really start earlier
    cut_stop: bool = False


def _runs(inside: np.ndarray) -> list[tuple[int, int]]:
    """First and last index of each run of True."""
    steps = np.diff(np.concatenate(([0], inside.astype(int), [0])))
    return list(zip(np.flatnonzero(steps == 1).tolist(), (np.flatnonzero(steps == -1) - 1).tolist()))


def _edge(times: np.ndarray, margin: np.ndarray, inside: int, outside: int) -> tuple[float, bool]:
    """When the margin crosses zero between two samples, or the inside sample and True if the other is unknown."""
    if not 0 <= outside < len(times) or np.isnan(margin[outside]):
        return float(times[inside]), True
    fraction = margin[inside] / (margin[inside] - margin[outside])
    return float(times[inside] + fraction * (times[outside] - times[inside])), False


def _span(times: np.ndarray, margin: np.ndarray, first: int, last: int) -> Span:
    start, cut_start = _edge(times, margin, first, first - 1)
    stop, cut_stop = _edge(times, margin, last, last + 1)
    return Span(start, stop, cut_start, cut_stop)


def spans_within(times: np.ndarray, margin: np.ndarray) -> list[Span]:
    """Where the margin is positive. NaN is unknown: it cuts a span, and is never bridged."""
    spans = (_span(times, margin, first, last) for first, last in _runs(margin >= 0))
    return [s for s in spans if s.stop > s.start]


def _overlap(a: Span, b: Span) -> Span:
    start, stop = max(a.start, b.start), min(a.stop, b.stop)
    return Span(start, stop,
                any(s.cut_start for s in (a, b) if s.start == start),
                any(s.cut_stop for s in (a, b) if s.stop == stop))


def intersect(a: list[Span], b: list[Span]) -> list[Span]:
    overlaps, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        overlap = _overlap(a[i], b[j])
        if overlap.stop > overlap.start:
            overlaps.append(overlap)
        if a[i].stop < b[j].stop:
            i += 1
        else:
            j += 1
    return overlaps


def merge(spans: list[Span], gap: float) -> list[Span]:
    merged: list[Span] = []
    for span in spans:
        if merged and span.start - merged[-1].stop <= gap:
            before = merged.pop()
            span = Span(before.start, span.stop, before.cut_start, span.cut_stop)
        merged.append(span)
    return merged


def drop_short(spans: list[Span], duration: float) -> list[Span]:
    return [s for s in spans if s.stop - s.start >= duration]
