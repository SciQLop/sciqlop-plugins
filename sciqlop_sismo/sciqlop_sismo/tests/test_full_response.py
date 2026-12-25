"""Removing the full instrument response, on a seismometer whose exact answer is known."""
import inspect
from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np
import pytest
from obspy import Stream, Trace, UTCDateTime
from obspy.core.inventory import Channel, Inventory, Network, Response, Station

from sciqlop_sismo.virtual_products import build_live_callback

T0 = datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp()
NSLC = ("G", "SSB", "00", "HHZ")
RATE, SENSITIVITY, CORNER_HZ = 20.0, 1e9, 0.1
KNOWN = dict(nslc=NSLC, routing="IRIS", sampling_rate_hz=RATE, path=None,
             sensitivity=SENSITIVITY, input_units="M/S")


def _inventory(input_units="M/S", start="2020-01-01"):
    w = 2 * np.pi * CORNER_HZ
    pole = complex(-w * np.sqrt(0.5), w * np.sqrt(0.5))
    response = Response.from_paz(zeros=[0j, 0j], poles=[pole, pole.conjugate()], stage_gain=SENSITIVITY,
                                 stage_gain_frequency=2.0, input_units=input_units, output_units="COUNTS",
                                 normalization_frequency=2.0)
    channel = Channel("HHZ", "00", latitude=0, longitude=0, elevation=0, depth=0, sample_rate=RATE,
                      start_date=UTCDateTime(start), response=response)
    station = Station("SSB", latitude=0, longitude=0, elevation=0, channels=[channel])
    return Inventory(networks=[Network("G", stations=[station])], source="test")


def _recorded(frequency, start, stop, velocity=1e-3, inventory=None):
    """What the seismometer writes while the ground moves as a sine of `velocity` m/s."""
    response = (inventory or _inventory())[0][0][0].response
    gain = response.get_evalresp_response_for_frequencies([frequency], output="DEF")[0]
    t = np.arange(start, stop, 1 / RATE)
    counts = velocity * np.abs(gain) * np.sin(2 * np.pi * frequency * (t - T0) + np.angle(gain))
    header = dict(zip(("network", "station", "location", "channel"), NSLC),
                  sampling_rate=RATE, starttime=UTCDateTime(start))
    return Trace(data=counts, header=header)


class _DataCentre:
    def __init__(self, frequency=0.02, inventory=None, gap=None):
        self.frequency, self.inventory, self.gap = frequency, inventory or _inventory(), gap
        self.asked, self.response_requests = [], 0

    def stream(self, nslc, start, stop, **_):
        self.asked.append((start.timestamp(), stop.timestamp()))
        trace = _recorded(self.frequency, start.timestamp(), stop.timestamp(), inventory=self.inventory)
        if self.gap is None:
            return Stream([trace])
        a, b = (UTCDateTime(T0 + s) for s in self.gap)
        return Stream([trace.slice(endtime=a), trace.slice(starttime=b)])

    def response(self, nslc, **_):
        self.response_requests += 1
        return self.inventory

    def __enter__(self):
        self.patches = [patch("sciqlop_sismo.worker.fetch_stream", side_effect=self.stream),
                        patch("sciqlop_sismo.response.fetch_response", side_effect=self.response)]
        [p.start() for p in self.patches]
        return self

    def __exit__(self, *_):
        [p.stop() for p in self.patches]


def _plot(kind="waveform", length=1200, full_response=True, band=(0.005, 5.0), **overrides):
    callback = build_live_callback(kind=kind, **{**KNOWN, **overrides})
    return callback(T0, T0 + length, band_min_hz=band[0], band_max_hz=band[1], full_response=full_response)


def _truth(v, frequency, velocity=1e-3):
    seconds = (v.time - np.datetime64(int(T0 * 1e9), "ns")) / np.timedelta64(1, "s")
    return velocity * np.sin(2 * np.pi * frequency * seconds)


def test_a_slow_motion_gets_its_true_size_back():
    with _DataCentre(frequency=0.02):
        full, simple = _plot(), _plot(full_response=False)
    assert full.unit == "m/s"
    np.testing.assert_allclose(full.values[:, 0], _truth(full, 0.02), atol=3e-5)
    assert np.abs(simple.values).max() < 0.1e-3  # the seismometer hardly sees 50 s waves


def test_the_ends_of_the_plot_are_not_damped():
    with _DataCentre(frequency=0.02):
        v = _plot()
    assert len(v.values) == pytest.approx(1200 * RATE, abs=1)
    for end in (slice(0, 1000), slice(-1000, None)):
        assert np.abs(v.values[end]).max() == pytest.approx(1e-3, rel=0.05)


@pytest.mark.parametrize("units", ["M/S", "M/S**2", "PA"])
def test_both_corrections_agree_where_the_instrument_is_flat(units):
    with _DataCentre(frequency=2.0, inventory=_inventory(units)):
        full = _plot(input_units=units, band=(0.5, 5.0), length=120)
        simple = _plot(input_units=units, band=(0.5, 5.0), length=120, full_response=False)
    assert full.unit == simple.unit
    middle = slice(500, -500)
    assert np.std(full.values[middle]) == pytest.approx(np.std(simple.values[middle]), rel=0.01)


def test_a_gap_stays_a_gap():
    with _DataCentre(frequency=0.05, gap=(500, 700)):
        v = _plot()
    seconds = (v.time - np.datetime64(int(T0 * 1e9), "ns")) / np.timedelta64(1, "s")
    assert np.isnan(v.values[(seconds > 501) & (seconds < 699)]).all()
    assert np.isfinite(v.values[(seconds < 499) | (seconds > 701)]).all()


@pytest.mark.parametrize("frequency, gained_db", [(CORNER_HZ, 3.0), (5.0, 0.0)])
def test_the_spectrogram_is_corrected_too(frequency, gained_db):
    with _DataCentre(frequency=frequency):
        full, simple = _plot("spectrogram"), _plot("spectrogram", full_response=False)
    assert full.values.max() - simple.values.max() == pytest.approx(gained_db, abs=0.5)


def test_the_response_is_asked_once():
    with _DataCentre() as centre:
        _plot()
        _plot(length=600)
        _plot("spectrogram")
        assert centre.response_requests == 1


def test_the_response_is_only_asked_when_wanted():
    with _DataCentre() as centre:
        _plot(full_response=False)
        assert centre.response_requests == 0 and centre.asked


def test_an_instrument_replaced_just_before_the_plot_is_the_one_used():
    # The extra data read before the plot was still recorded with the old one.
    with _DataCentre(inventory=_inventory(start=UTCDateTime(T0) - 60)):
        assert _plot() is not None


def test_a_date_without_response_is_said_and_asked_again():
    with _DataCentre(inventory=_inventory(start="2026-02-01")) as centre:
        for _ in range(2):
            with pytest.raises(ValueError, match="G.SSB.00.HHZ.*2026-01-05"):
                _plot()
        assert centre.response_requests == 2


def test_the_choice_is_only_there_when_it_can_work():
    names = lambda kind, **kw: list(inspect.signature(build_live_callback(kind=kind, **{**KNOWN, **kw})).parameters)
    assert "full_response" in names("waveform") and "full_response" in names("spectrogram")
    assert "full_response" not in names("raw")
    assert "full_response" not in names("waveform", sensitivity=None)  # its axis says counts
    assert "full_response" not in names("waveform", routing="local:abc")
    # ObsPy silently converts these to metres: 1e9 away from what the axis says.
    assert "full_response" not in names("waveform", input_units="NM/S")
