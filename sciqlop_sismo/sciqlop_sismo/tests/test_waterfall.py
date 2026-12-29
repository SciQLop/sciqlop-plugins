"""Waterfall (record section) of several channels: ordering, common grid, live feed."""
from datetime import datetime, timezone

import numpy as np
import pytest
from speasy.core.data_containers import DataContainer, VariableTimeAxis
from speasy.products.variable import SpeasyVariable


def _row(sta, lat, lon):
    return {"network": "G", "station": sta, "location": "00", "channel": "HHZ",
            "latitude": lat, "longitude": lon}


def _variable(t0: float, t1: float, rate_hz: float, value=None):
    times = np.arange(t0, t1, 1.0 / rate_hz)
    data = np.sin(times) if value is None else np.full(len(times), value, dtype=float)
    axis = VariableTimeAxis(values=(times * 1e9).astype("int64").astype("datetime64[ns]"))
    return SpeasyVariable(axes=[axis], values=DataContainer(data.reshape(-1, 1)), columns=["HHZ"])


def waterfall_matrix(variables, t0, t1, points):
    from sciqlop_sismo.waterfall import common_grid, resample

    grid = common_grid(t0, t1, points)
    return grid, np.vstack([resample(v, grid) for v in variables])


def test_rows_are_ordered_nearest_first_from_the_event():
    from sciqlop_sismo.waterfall import order_rows

    far, near, mid = _row("FAR", 0.0, 60.0), _row("NEAR", 0.0, 1.0), _row("MID", 0.0, 20.0)
    assert [r["station"] for r in order_rows([far, near, mid], origin=(0.0, 0.0))] == [
        "NEAR", "MID", "FAR"]


def test_rows_keep_selection_order_without_an_event():
    from sciqlop_sismo.waterfall import order_rows

    rows = [_row("B", 0.0, 60.0), _row("A", 0.0, 1.0)]
    assert order_rows(rows, origin=None) == rows


def test_rows_without_coordinates_go_last_instead_of_failing():
    from sciqlop_sismo.waterfall import order_rows

    lost = {**_row("LOST", 0.0, 0.0), "latitude": None, "longitude": None}
    rows = [lost, _row("NEAR", 0.0, 1.0)]
    assert [r["station"] for r in order_rows(rows, origin=(0.0, 0.0))] == ["NEAR", "LOST"]


def test_traces_sit_at_their_epicentral_distance():
    """A record section's y axis is the distance: that is what shows the moveout."""
    from sciqlop_sismo.waterfall import TRACE_GAIN, trace_layout

    rows = [_row("NEAR", 0.0, 1.0), _row("MID", 0.0, 20.0), _row("FAR", 0.0, 60.0)]
    offsets, gain = trace_layout(rows, origin=(0.0, 0.0))
    assert np.allclose(offsets, [1.0, 20.0, 60.0])
    assert gain == pytest.approx(TRACE_GAIN * 19.0), "swing sized by the tightest gap"


def test_traces_are_evenly_spaced_without_an_event_or_coordinates():
    from sciqlop_sismo.waterfall import TRACE_GAIN, trace_layout

    rows = [_row("A", 0.0, 1.0), _row("B", 0.0, 20.0)]
    assert trace_layout(rows, origin=None)[0].tolist() == [0.0, 1.0]
    lost = [rows[0], {**rows[1], "latitude": None}]
    offsets, gain = trace_layout(lost, origin=(0.0, 0.0))
    assert offsets.tolist() == [0.0, 1.0] and gain == TRACE_GAIN


def test_co_located_stations_fall_back_to_even_spacing():
    from sciqlop_sismo.waterfall import trace_layout

    rows = [_row("A", 0.0, 10.0), _row("B", 0.0, 10.0)]
    assert trace_layout(rows, origin=(0.0, 0.0))[0].tolist() == [0.0, 1.0]


def _station_channels(sta, lon, locs, chans):
    return [{**_row(sta, 0.0, lon), "location": loc, "channel": cha} for loc in locs for cha in chans]


def _kip_and_th04():
    """The real selection that broke 0.4.2: KIP has 9 channels at one distance
    (3 location codes x 3 components), TH04 has 3."""
    from sciqlop_sismo.waterfall import order_rows

    rows = (_station_channels("KIP", 33.0, ["00", "10", "60"], ["BH1", "BH2", "BHZ"])
            + _station_channels("TH04", 38.2, [""], ["HHE", "HHN", "HHZ"]))
    return order_rows(rows, origin=(0.0, 0.0))


def test_channels_at_one_distance_fan_out_instead_of_overlapping():
    from sciqlop_sismo.waterfall import trace_layout

    offsets, gain = trace_layout(_kip_and_th04(), origin=(0.0, 0.0))
    gaps = np.diff(offsets)
    assert (gaps > 0).all(), "two traces on one y overlap completely"
    assert 2 * gain < gaps.min(), "neighbouring swings must not overlap"
    assert offsets[0] == pytest.approx(33.0) and offsets[-1] < 38.2 + 2.0


def test_every_trace_gets_its_own_short_tick_label():
    """Joining the names of co-located channels into one tick made a label as
    wide as the window, and Qt squeezed the plot into a sliver to fit it."""
    from sciqlop_sismo.waterfall import tick_labels, trace_layout, trace_names

    from sciqlop_sismo.waterfall import trace_distances

    rows = _kip_and_th04()
    offsets, _ = trace_layout(rows, origin=(0.0, 0.0))
    labels = tick_labels(trace_names(rows, trace_distances(rows, (0.0, 0.0))), offsets)
    assert len(labels) == len(rows)
    assert max(len(text) for text in labels.values()) <= len("DY.TH04.00.HHZ 180.0°")
    assert "/" not in "".join(labels.values())


def test_y_extent_covers_every_trace_and_its_swing():
    """SciQLop never refits the y axis to a waterfall's offsets (it stays at its
    default 0..5), so traces at 2..20 deg were clipped: the plot must set it."""
    from sciqlop_sismo.waterfall import y_extent

    lo, hi = y_extent(np.array([2.1, 5.0, 19.9]), gain=2.0)
    assert lo < 2.1 - 2.0 and hi > 19.9 + 2.0
    assert lo > 2.1 - 2 * 2.0 and hi < 19.9 + 2 * 2.0


def test_trace_label_is_the_full_channel_code():
    from sciqlop_sismo.waterfall import trace_label

    assert trace_label(_row("SSB", 0, 0)) == "G.SSB.00.HHZ"


def test_matrix_puts_every_channel_on_one_shared_grid():
    t0, t1 = 1000.0, 1100.0
    x, z = waterfall_matrix([_variable(t0, t1, 100.0), _variable(t0, t1, 20.0)], t0, t1, points=500)
    assert x.shape == (500,) and z.shape == (2, 500)
    assert x[0] == t0 and x[-1] == t1
    assert np.isfinite(z[:, 1:-1]).all()


def test_missing_or_partial_channels_become_nan_not_flat_lines():
    t0, t1 = 0.0, 100.0
    x, z = waterfall_matrix([None, _variable(50.0, 100.0, 10.0, value=3.0)], t0, t1, points=101)
    assert np.isnan(z[0]).all()
    assert np.isnan(z[1][x < 49.0]).all()
    assert np.allclose(z[1][(x > 51.0) & (x < 99.0)], 3.0)


def test_grid_breaks_across_a_gap_inside_a_trace():
    var = _variable(0.0, 100.0, 10.0, value=1.0)
    values = np.asarray(var.values).copy()
    values[400:600] = np.nan
    gapped = SpeasyVariable(axes=[var.axes[0]], values=DataContainer(values), columns=["HHZ"])
    x, z = waterfall_matrix([gapped], 0.0, 100.0, points=101)
    assert np.isnan(z[0][(x > 41.0) & (x < 59.0)]).all()


class _Range:
    def __init__(self, start, stop):
        self._start, self._stop = start, stop

    def start(self):
        return self._start

    def stop(self):
        return self._stop


def _feed(qtbot, fetch, sink, jobs=None):
    from sciqlop_sismo.waterfall import LiveWaterfall

    run = (lambda job: job()) if jobs is None else jobs.append
    feed = LiveWaterfall(fetch=fetch, uids=["a", "b"], sink=sink, run=run, debounce_ms=0, points=11)
    return feed


def test_range_change_fetches_every_channel_and_pushes_one_matrix(qtbot):
    fetched, pushed = [], []

    def fetch(uid, t0, t1):
        fetched.append((uid, t0, t1))
        return _variable(t0, t1, 1.0, value=1.0)

    feed = _feed(qtbot, fetch, lambda x, y, z: pushed.append((x, y, z)))
    feed.on_range_changed(_Range(0.0, 10.0))
    qtbot.waitUntil(lambda: len(pushed) == 1, timeout=2000)
    assert fetched == [("a", 0.0, 10.0), ("b", 0.0, 10.0)]
    x, y, z = pushed[0]
    assert list(y) == [0, 1] and z.shape == (2, 11)


def test_a_slow_stale_result_never_overwrites_a_newer_one(qtbot):
    jobs, pushed = [], []
    feed = _feed(qtbot, lambda uid, t0, t1: _variable(t0, t1, 1.0, value=t0),
                 lambda x, y, z: pushed.append(x[0]), jobs=jobs)
    feed.on_range_changed(_Range(0.0, 10.0))
    qtbot.waitUntil(lambda: len(jobs) == 1, timeout=2000)
    feed.on_range_changed(_Range(100.0, 110.0))
    qtbot.waitUntil(lambda: len(jobs) == 2, timeout=2000)
    jobs[1]()
    jobs[0]()
    qtbot.wait(50)
    assert pushed == [100.0]


def test_a_failing_channel_becomes_an_empty_trace_and_is_reported(qtbot):
    pushed, failures = [], []

    def fetch(uid, t0, t1):
        if uid == "b":
            raise RuntimeError("timeout")
        return _variable(t0, t1, 1.0, value=1.0)

    from sciqlop_sismo.waterfall import LiveWaterfall

    feed = LiveWaterfall(fetch=fetch, uids=["a", "b"], sink=lambda x, y, z: pushed.append(z),
                         run=lambda job: job(), debounce_ms=0, points=11,
                         on_failures=failures.append)
    feed.on_range_changed(_Range(0.0, 10.0))
    qtbot.waitUntil(lambda: len(pushed) == 1, timeout=2000)
    assert np.isnan(pushed[0][1]).all() and not np.isnan(pushed[0][0]).all()
    assert failures and "b" in failures[0][0]


def test_the_plot_is_busy_from_the_request_to_the_last_data(qtbot):
    from sciqlop_sismo.waterfall import LiveWaterfall

    jobs, busy = [], []
    feed = LiveWaterfall(fetch=lambda uid, t0, t1: _variable(t0, t1, 1.0, value=1.0), uids=["a"], sink=lambda *a: None,
                         run=jobs.append, debounce_ms=0, points=11, show_busy=busy.append)
    feed.on_range_changed(_Range(0.0, 10.0))
    qtbot.waitUntil(lambda: len(jobs) == 1, timeout=2000)
    feed.on_range_changed(_Range(5.0, 15.0))
    qtbot.waitUntil(lambda: len(jobs) == 2, timeout=2000)
    jobs[0]()
    assert busy and all(busy), "an older answer does not end the newer request"
    jobs[1]()
    assert busy[-1] is False


def test_a_closed_panel_stops_the_feed_instead_of_raising(qtbot):
    calls = []

    def dead_sink(x, y, z):
        calls.append(1)
        raise ValueError("The waterfall graph does not exist anymore.")

    feed = _feed(qtbot, lambda uid, t0, t1: None, dead_sink)
    feed.on_range_changed(_Range(0.0, 10.0))
    qtbot.waitUntil(lambda: len(calls) == 1, timeout=2000)
    feed.on_range_changed(_Range(10.0, 20.0))
    qtbot.wait(50)
    assert calls == [1]


def test_labels_state_the_true_distance_not_the_fanned_out_row():
    from sciqlop_sismo.waterfall import trace_distances, trace_names

    rows = _kip_and_th04()
    names = trace_names(rows, trace_distances(rows, (0.0, 0.0)))
    assert {n.split(" ")[1] for n in names if ".KIP." in n} == {"33.0°"}
    assert trace_names(rows[:2], None) == ["G.KIP.00.BH1", "G.KIP.00.BH2"]
