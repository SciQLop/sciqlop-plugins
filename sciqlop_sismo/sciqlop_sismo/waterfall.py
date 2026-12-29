"""Live waterfall (record section) of several channels in one plot.

SciQLop's Waterfall takes static arrays on one shared x grid, so the live
part is ours: on every panel range change, refetch each channel's processed
waveform (through the provider's cache), resample it onto a common grid and
push the matrix with `Waterfall.set_data`.
"""
from __future__ import annotations

import math
from typing import Callable, Optional, Sequence

import numpy as np
from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal
from speasy.core import datetime64_to_epoch

# simplify: linear interpolation onto a fixed grid can skip short spikes.
# Upgrade path: a per-bin min/max envelope (what NeoQCP does for line plots).
DEFAULT_POINTS = 4000
TRACE_GAIN = 0.45  # normalized traces are ±1; × the mean gap keeps neighbours apart
DEBOUNCE_MS = 200


def trace_label(row: dict) -> str:
    return f"{row['network']}.{row['station']}.{row['location']}.{row['channel']}"


def waveform_uid(row: dict) -> str:
    return f"{row['network']}/{row['station']}/{row['location']}.{row['channel']}/waveform"


def _distance_deg(row: dict, origin: tuple[float, float]) -> float:
    from obspy.geodetics import locations2degrees

    lat, lon = row.get("latitude"), row.get("longitude")
    if lat is None or lon is None:
        return math.inf
    return locations2degrees(origin[0], origin[1], lat, lon)


def order_rows(rows: Sequence[dict], origin: Optional[tuple[float, float]]) -> list[dict]:
    """Nearest-first to the event `origin` (lat, lon); selection order without one."""
    if origin is None:
        return list(rows)
    return sorted(rows, key=lambda row: _distance_deg(row, origin))


def trace_distances(rows: Sequence[dict], origin: Optional[tuple[float, float]]):
    """Epicentral distance (°) per row, or None when they can't lay out a record
    section: no event, a station without coordinates, or all at one distance."""
    if origin is None or not rows:
        return None
    distances = np.array([_distance_deg(row, origin) for row in rows])
    if not np.isfinite(distances).all() or np.ptp(distances) == 0.0:
        return None
    return distances


def fan_out(distances: np.ndarray, min_gap: float) -> np.ndarray:
    """Sorted distances pushed up just enough that consecutive traces sit at least
    `min_gap` apart: y[i] = max(d[i], y[i-1] + min_gap). Channels of one station
    (components, location codes) share a distance and would otherwise overlap."""
    steps = np.arange(len(distances)) * min_gap
    return np.maximum.accumulate(distances - steps) + steps


def trace_layout(rows: Sequence[dict], origin: Optional[tuple[float, float]]):
    """(offsets, gain): each trace's y position and half-height. A trace sits at
    its distance — the record section's y axis, which shows the moveout — fanned
    out where channels tie; without usable distances, at its index. `rows` must
    be in distance order (`order_rows`)."""
    distances = trace_distances(rows, origin)
    if distances is None:
        return np.arange(len(rows), dtype=float), TRACE_GAIN
    offsets = fan_out(distances, min_gap=float(np.ptp(distances)) / (2 * len(rows)))
    return offsets, TRACE_GAIN * float(np.diff(offsets).min())


def common_grid(t0: float, t1: float, points: int) -> np.ndarray:
    return np.linspace(t0, t1, points)


def resample(variable, grid: np.ndarray) -> np.ndarray:
    """One trace on `grid`: NaN where the channel has no samples (outside its
    coverage, or across a NaN gap), so the waterfall line breaks there."""
    if variable is None or len(variable) == 0:
        return np.full(len(grid), np.nan)
    times = datetime64_to_epoch(variable.time)
    values = np.asarray(variable.values, dtype=np.float64).reshape(len(times), -1)[:, 0]
    return np.interp(grid, times, values, left=np.nan, right=np.nan)


class LiveWaterfall(QObject):
    """Refetches every channel when the panel's time range changes.

    Fetches run off the GUI thread; each carries a generation number so a slow,
    stale result never overwrites a newer one. A sink that raises ValueError
    (the waterfall graph was destroyed with its panel) stops the feed."""

    _computed = Signal(int, object)

    def __init__(self, fetch: Callable, uids: Sequence[str], sink: Callable, *,
                 run: Optional[Callable] = None, debounce_ms: int = DEBOUNCE_MS,
                 points: int = DEFAULT_POINTS,
                 on_failures: Callable[[list[str]], None] = lambda failures: None,
                 show_busy: Callable[[bool], None] = lambda busy: None):
        super().__init__()
        self._fetch, self._uids, self._sink = fetch, list(uids), sink
        self._run = run or QThreadPool.globalInstance().start
        self._points = points
        self._on_failures = on_failures
        self._show_busy = show_busy
        self._generation = 0
        self._window = None
        self.stopped = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._launch)
        self._computed.connect(self._deliver)

    def on_range_changed(self, time_range) -> None:
        self.request(float(time_range.start()), float(time_range.stop()))

    def request(self, t0: float, t1: float) -> None:
        if self.stopped:
            return
        self._window = (t0, t1)
        self._show_busy(True)
        self._timer.start()

    def _launch(self) -> None:
        self._generation += 1
        generation, (t0, t1) = self._generation, self._window
        self._run(lambda: self._computed.emit(generation, self._compute(t0, t1)))

    def _compute(self, t0: float, t1: float):
        grid = common_grid(t0, t1, self._points)
        rows, failures = [], []
        for uid in self._uids:
            try:
                rows.append(resample(self._fetch(uid, t0, t1), grid))
            except Exception as exc:  # noqa: BLE001 — one bad channel must not blank the others
                rows.append(np.full(len(grid), np.nan))
                failures.append(f"{uid}: {type(exc).__name__}: {exc}")
        return grid, np.vstack(rows), failures

    def _deliver(self, generation: int, result) -> None:
        if self.stopped or generation != self._generation:
            return
        if not self._timer.isActive():
            self._show_busy(False)
        grid, z, failures = result
        try:
            self._sink(grid, np.arange(len(z)), z)
        except ValueError:
            self.stopped = True
            return
        if failures:
            self._on_failures(failures)


def y_extent(offsets: np.ndarray, gain: float) -> tuple[float, float]:
    """The y range holding every trace's full ±gain swing, plus a small margin."""
    margin = 1.2 * gain
    return float(np.min(offsets)) - margin, float(np.max(offsets)) + margin


def trace_names(rows: Sequence[dict], distances: Optional[np.ndarray]) -> list[str]:
    """Labels state the true distance, never the fanned-out row position."""
    if distances is None:
        return [trace_label(row) for row in rows]
    return [f"{trace_label(row)} {d:.1f}°" for d, row in zip(distances, rows)]


def tick_labels(names: Sequence[str], offsets: np.ndarray) -> dict[float, str]:
    """One short tick per trace. Offsets are distinct (see `fan_out`), so no two
    traces compete for a tick — and names are never joined: Qt widens the axis
    to the longest label, squeezing the plot."""
    return {float(y): name for y, name in zip(offsets, names)}


def _label_ticks(plot, labels: dict) -> None:
    try:
        plot.set_axis_tick_labels("y", labels)
    except AttributeError:
        pass  # text ticks need SciQLop >= 0.14; the traces still plot unlabelled


def _name_legend_entries(graph, names: list[str]) -> None:
    # Reach-through: user_api's Waterfall has no labels setter and creates the
    # graph with labels=[], so the legend falls back to "component N".
    try:
        graph._impl.set_labels(names)
    except (AttributeError, RuntimeError):
        pass


def _busy_marker(graph) -> Callable[[bool], None]:
    """SciQLop marks the plots it downloads for; these data come from us. No public way to say so."""
    def show(busy: bool) -> None:
        try:
            graph._impl.setProperty("busy", busy)
        except (AttributeError, RuntimeError):
            pass  # closed with its panel
    return show


def plot_live_waterfall(panel, rows: Sequence[dict], origin: Optional[tuple[float, float]],
                        fetch: Callable, t0: float, t1: float,
                        on_failures: Callable[[list[str]], None]) -> LiveWaterfall:
    """One waterfall plot in `panel`, kept in sync with the panel's time range.
    `rows` must already be ordered (see `order_rows`). Keep the returned feed
    referenced: once collected, its timer and range connection die silently."""
    grid = common_grid(t0, t1, DEFAULT_POINTS)
    empty = np.full((len(rows), len(grid)), np.nan)
    offsets, gain = trace_layout(rows, origin)
    graph = panel.waterfall(grid, offsets, empty, name="waterfall",
                            normalize=True, offsets=offsets, gain=gain)
    names = trace_names(rows, trace_distances(rows, origin))
    plot = panel.plots[-1]
    # SciQLop never refits the y axis to a waterfall's offsets: it stays at its default 0..5.
    plot.set_axis_range("y", *y_extent(offsets, gain))
    _label_ticks(plot, tick_labels(names, offsets))
    _name_legend_entries(graph, names)
    feed = LiveWaterfall(fetch=fetch, uids=[waveform_uid(r) for r in rows],
                         sink=graph.set_data, on_failures=on_failures, show_busy=_busy_marker(graph))
    # Reach-through: user_api exposes no public "time range changed" hook; it
    # wires its own live histograms to this same signal.
    panel._impl.time_range_changed.connect(feed.on_range_changed)
    feed.request(t0, t1)
    return feed
