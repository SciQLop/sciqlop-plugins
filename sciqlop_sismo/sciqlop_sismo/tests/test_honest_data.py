"""What the plots say must be true: units, gaps, and "no data" versus "could not ask"."""
import inspect
from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np
import pytest
from obspy import Stream, Trace, UTCDateTime

from sciqlop_sismo.virtual_products import build_live_callback

T0 = datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp()
NSLC = ("G", "SSB", "00", "HHZ")


def _trace(offset_s, npts, rate=100.0, amplitude=1000.0):
    t = np.arange(npts) / rate
    return Trace(data=amplitude * np.sin(2 * np.pi * 2.0 * t),
                 header=dict(zip(("network", "station", "location", "channel"), NSLC),
                             sampling_rate=rate, starttime=UTCDateTime(T0) + offset_s))


def _callback(kind, **overrides):
    snapshot = dict(nslc=NSLC, routing="IRIS", sampling_rate_hz=100.0, path=None)
    return build_live_callback(kind=kind, **{**snapshot, **overrides})


def _fetch(**kwargs):
    return patch("sciqlop_sismo.worker.fetch_stream", **kwargs)


def test_a_waveform_without_a_known_sensitivity_is_in_counts():
    with _fetch(return_value=Stream([_trace(0, 6000)])):
        assert _callback("waveform")(T0, T0 + 60).unit == "counts"


def test_a_waveform_is_divided_by_the_channel_sensitivity():
    with _fetch(return_value=Stream([_trace(0, 6000)])):
        counts = _callback("waveform")(T0, T0 + 60)
        velocity = _callback("waveform", sensitivity=2e9, input_units="M/S")(T0, T0 + 60)
    assert velocity.unit == "m/s"
    np.testing.assert_allclose(velocity.values * 2e9, counts.values)


def test_an_accelerometer_is_not_labelled_as_a_velocity():
    with _fetch(return_value=Stream([_trace(0, 6000)])):
        v = _callback("waveform", sensitivity=4e5, input_units="M/S**2")(T0, T0 + 60)
    assert v.unit == "m/s²"


def test_the_raw_product_stays_in_counts():
    with _fetch(return_value=Stream([_trace(0, 6000)])):
        v = _callback("raw", sensitivity=2e9, input_units="M/S")(T0, T0 + 60)
    assert v.unit == "counts" and v.values.max() == pytest.approx(1000.0, rel=1e-2)


def test_the_spectrogram_goes_on_after_a_gap():
    with _fetch(return_value=Stream([_trace(0, 1000), _trace(30, 500), _trace(40, 2000)])):
        v = _callback("spectrogram")(T0, T0 + 60)
    seconds = (v.time - np.datetime64(int(T0 * 1e9), "ns")) / np.timedelta64(1, "s")
    assert seconds.max() > 55
    assert ((seconds > 30) & (seconds < 35)).any()
    assert not ((seconds > 10) & (seconds < 30)).any()
    assert np.all(np.diff(seconds) > 0)


def test_a_piece_too_short_for_the_spectrogram_does_not_change_its_frequencies():
    with _fetch(return_value=Stream([_trace(0, 100), _trace(30, 2000)])):
        v = _callback("spectrogram")(T0, T0 + 60)
    assert v.values.shape[1] == 129


def test_a_dead_channel_does_not_give_minus_3000_db():
    from sciqlop_sismo.stream_to_variable import spectrogram_from_stream
    dead = _trace(0, 1000, amplitude=0.0)
    v = spectrogram_from_stream(Stream([dead]), channel="HHZ")
    assert np.isnan(v.values).all()


def test_an_empty_answer_from_a_router_is_asked_again():
    """ObsPy's router turns a data centre that is down into an empty stream: stored as
    "no data", that hour stayed empty for good."""
    with _fetch(side_effect=[Stream(), Stream([_trace(0, 6000)])]):
        callback = _callback("raw", routing="iris-federator")
        assert callback(T0, T0 + 60) is None
        assert callback(T0, T0 + 60) is not None


def test_an_empty_answer_from_the_data_centre_itself_is_remembered():
    with _fetch(return_value=Stream()) as fetch:
        callback = _callback("raw", routing="IRIS")
        assert callback(T0, T0 + 60) is None
        assert callback(T0, T0 + 60) is None
    assert fetch.call_count == 1


@pytest.mark.parametrize("routing", ["iris-federator", "eida-routing"])
def test_hours_wrongly_stored_as_empty_by_older_versions_are_not_read(routing):
    import hashlib

    from sciqlop_sismo.worker import raw_cache_key
    old_digest = hashlib.sha256(routing.encode()).hexdigest()[:8]
    assert not raw_cache_key("G/SSB/00.HHZ", routing).endswith(old_digest)


def test_a_failed_download_is_an_error_not_an_empty_plot():
    with _fetch(side_effect=ConnectionError("server unreachable")):
        with pytest.raises(ConnectionError, match="unreachable"):
            _callback("waveform")(T0, T0 + 60)


def test_a_missing_local_file_is_an_error_that_names_it(tmp_path):
    gone = str(tmp_path / "gone.mseed")
    with pytest.raises(FileNotFoundError, match="gone.mseed"):
        _callback("waveform", routing="local:deadbeef", path=gone)(T0, T0 + 60)


def test_the_filter_band_can_be_set_on_each_plot():
    callback = _callback("waveform", bandpass_min_hz=0.5, bandpass_max_hz=5.0)
    knobs = inspect.signature(callback).parameters
    assert (knobs["band_min_hz"].default, knobs["band_max_hz"].default) == (0.5, 5.0)
    with _fetch(return_value=Stream([_trace(0, 6000)])):
        kept = callback(T0, T0 + 60)
        removed = callback(T0, T0 + 60, band_min_hz=8.0, band_max_hz=20.0)
    assert np.abs(removed.values).mean() < 0.05 * np.abs(kept.values).mean()


def test_a_band_given_upside_down_still_works():
    with _fetch(return_value=Stream([_trace(0, 6000)])):
        a = _callback("waveform")(T0, T0 + 60, band_min_hz=1.0, band_max_hz=5.0)
        b = _callback("waveform")(T0, T0 + 60, band_min_hz=5.0, band_max_hz=1.0)
    np.testing.assert_array_equal(a.values, b.values)


def test_the_raw_product_has_no_filter_setting():
    assert list(inspect.signature(_callback("raw")).parameters) == ["start", "stop"]


def test_the_axes_say_what_they_show():
    """Out-of-process products come back as bare arrays, so SciQLop only knows what is declared."""
    from sciqlop_sismo.virtual_products import hint_spec
    known = {"sensitivity": 2e9, "input_units": "M/S"}
    assert hint_spec("raw", known)["y"]["unit"] == "counts"
    assert hint_spec("waveform", known)["y"]["unit"] == "m/s"
    assert hint_spec("waveform", {})["y"]["unit"] == "counts"
    spectrogram = hint_spec("spectrogram", known)
    assert spectrogram["y2"]["unit"] == "Hz"
    assert spectrogram["z"]["scale"] == "linear"  # already in dB
    assert "m/s" in spectrogram["z"]["unit"]


def test_strong_low_frequencies_do_not_leak_as_stripes_over_the_high_ones():
    from sciqlop_sismo.stream_to_variable import spectrogram_from_stream
    swell = _trace(0, 6000)
    swell.data = 1e6 * np.sin(2 * np.pi * 0.5 * np.arange(6000) / 100.0)
    v = spectrogram_from_stream(Stream([swell]), channel="HHZ")
    high = v.values[:, v.axes[1].values > 20.0]
    assert np.nanmax(v.values) - np.nanmax(high) > 100  # dB; 88 with SciPy's default window


class _RunsCode:
    def __init__(self, flag):
        self.flag = flag

    def __reduce__(self):
        return open, (self.flag, "w")


@pytest.mark.parametrize("read", ["worker.read_local", "local_files.import_file"])
def test_a_disguised_pickle_file_never_runs_its_code(tmp_path, read):
    import importlib
    import pickle
    flag, disguised = tmp_path / "it_ran", tmp_path / "quake.mseed"
    looks_like_a_stream = b"\x80\x02cobspy.core.stream\nStream\n0"  # ObsPy < 1.5.2 then unpickles it
    disguised.write_bytes(looks_like_a_stream + pickle.dumps(_RunsCode(str(flag)), protocol=2)[2:])
    module, function = read.split(".")
    with pytest.raises(ValueError, match="quake.mseed"):
        getattr(importlib.import_module(f"sciqlop_sismo.{module}"), function)(disguised)
    assert not flag.exists()


@pytest.mark.parametrize("fmt", ["MSEED", "SAC", "GSE2", "SEGY"])
def test_the_offered_formats_are_read(tmp_path, fmt):
    from sciqlop_sismo.worker import read_local
    path = tmp_path / f"quake.{fmt.lower()}"
    trace = _trace(0, 500)
    trace.data = trace.data.astype(np.int32 if fmt in ("MSEED", "GSE2") else np.float32)
    trace.write(str(path), format=fmt)
    assert read_local(path)[0].stats.npts == 500
