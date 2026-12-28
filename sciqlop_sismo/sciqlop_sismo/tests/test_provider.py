"""Tests for sciqlop_sismo.provider — Speasy DataProvider integration."""
from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np
import pytest
from obspy import Stream, Trace, UTCDateTime
from speasy.products.variable import SpeasyVariable

from sciqlop_sismo.provider import SismoProvider
from sciqlop_sismo.local_files import ChannelInfo


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    p = SismoProvider()
    yield p


@pytest.fixture
def fake_stream():
    tr = Trace(
        data=np.linspace(0, 1, 1000, dtype=np.float64),
        header={
            "network": "G", "station": "SSB", "location": "00",
            "channel": "HHZ", "sampling_rate": 100.0,
            "starttime": UTCDateTime("2026-01-01T00:00:00"),
        },
    )
    return Stream([tr])


def _utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_provider_registers_under_sismo_name(provider):
    assert provider.provider_name == "sismo"


def test_initial_inventory_has_no_channels(provider):
    tree = provider.flat_inventory
    assert len(tree.parameters) == 0


def test_add_channel_creates_dataset_and_three_parameters(provider):
    provider.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    flat = provider.flat_inventory
    chan_params = [
        uid for uid in flat.parameters
        if uid.startswith("G/SSB/00.HHZ/")
    ]
    assert set(p.rsplit("/", 1)[-1] for p in chan_params) == {
        "waveform", "raw", "spectrogram",
    }
    assert "G/SSB/00.HHZ" in flat.datasets


def test_add_channel_idempotent(provider):
    kw = dict(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    provider.add_channel(**kw)
    provider.add_channel(**kw)
    flat = provider.flat_inventory
    waveforms = [uid for uid in flat.parameters if uid.endswith("/waveform")]
    assert len(waveforms) == 1


def test_remove_channel_deletes_dataset(provider):
    provider.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    provider.remove_channel("G", "SSB", "00", "HHZ")
    flat = provider.flat_inventory
    assert "G/SSB/00.HHZ" not in flat.datasets


def test_get_data_waveform_dispatches_through_fetch_and_pipeline(provider, fake_stream):
    provider.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    uid = "G/SSB/00.HHZ/waveform"
    with patch("sciqlop_sismo.worker.fetch_stream", return_value=fake_stream) as fs:
        var = provider.get_data(uid, _utc(2026, 1, 1), _utc(2026, 1, 1, 0, 1))
    fs.assert_called_once()
    assert isinstance(var, SpeasyVariable)
    assert var.unit == "counts"  # no sensitivity known for this channel
    assert var.values.shape[0] == 1000


def test_the_sensitivity_given_with_a_channel_is_used_and_survives_a_restart(provider, fake_stream):
    provider.add_channel(**_channel_kw(sensitivity=2e9, input_units="M/S"))
    with patch("sciqlop_sismo.worker.fetch_stream", return_value=fake_stream):
        for p in (provider, SismoProvider()):
            var = p.get_data("G/SSB/00.HHZ/waveform", _utc(2026, 1, 1), _utc(2026, 1, 1, 0, 1))
            assert var.unit == "m/s"


def test_adding_many_channels_writes_the_file_once(provider):
    with patch("sciqlop_sismo.provider.yaml.safe_dump", return_value="channels: []") as dump:
        for i in range(50):
            provider.add_channel(**_channel_kw(station=f"S{i}"), defer_refresh=True)
        assert dump.call_count == 0
        provider.update_inventory()
    assert dump.call_count == 1
    assert len(provider.channels()) == 50
    assert len([d for d in provider.flat_inventory.datasets if d.startswith("G/S")]) == 50


def test_removing_channels_takes_their_products_out_of_the_tree(tmp_path, monkeypatch):
    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    provider = SismoProvider(vp_factory=lambda *args, **kwargs: object())
    for station in ("A", "B", "C"):
        provider.add_channel(**_channel_kw(station=station))
    keys = [("G", station, "00", "HHZ") for station in ("A", "B")]
    with patch("sciqlop_sismo.provider.remove_virtual_product") as remove:
        provider.remove_channels(keys)
    assert [c["station"] for c in provider.channels()] == ["C"]
    assert sorted(call.args[0] for call in remove.call_args_list) == sorted(
        f"sismo/G/{s}/00.HHZ/{kind}" for s in ("A", "B") for kind in ("waveform", "raw", "spectrogram"))


def test_get_data_raw_skips_pipeline(provider, fake_stream):
    provider.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    uid = "G/SSB/00.HHZ/raw"
    with patch("sciqlop_sismo.worker.fetch_stream", return_value=fake_stream):
        var = provider.get_data(uid, _utc(2026, 1, 1), _utc(2026, 1, 1, 0, 1))
    assert var.unit == "counts"


def test_get_data_spectrogram_returns_2d_variable(provider, fake_stream):
    provider.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    uid = "G/SSB/00.HHZ/spectrogram"
    with patch("sciqlop_sismo.worker.fetch_stream", return_value=fake_stream):
        var = provider.get_data(uid, _utc(2026, 1, 1), _utc(2026, 1, 1, 0, 1))
    assert var.values.ndim == 2


def test_get_data_for_local_file_reads_file_instead_of_fdsn(provider, tmp_path):
    from obspy import Trace, Stream as ObsPyStream, UTCDateTime
    fp = tmp_path / "local.mseed"
    Trace(
        data=np.linspace(0, 1, 500, dtype=np.float32),
        header={
            "network": "XX", "station": "LOC", "location": "00",
            "channel": "HHZ", "sampling_rate": 100.0,
            "starttime": UTCDateTime("2026-01-01T00:00:00"),
        },
    ).write(str(fp), format="MSEED")

    from sciqlop_sismo.local_files import import_file
    info = import_file(fp)[0]
    provider.add_channel_from_local(info)

    uid = "XX/LOC/00.HHZ/waveform"
    with patch("sciqlop_sismo.worker.fetch_stream") as fs:
        var = provider.get_data(uid, _utc(2026, 1, 1), _utc(2026, 1, 1, 0, 1))
    fs.assert_not_called()
    assert var.values.shape[0] == 500


def test_inventory_persisted_to_yaml(tmp_path, monkeypatch):
    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    p1 = SismoProvider()
    p1.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    p2 = SismoProvider()
    assert "G/SSB/00.HHZ" in p2.flat_inventory.datasets


def test_remove_channel_persists_across_reload(tmp_path, monkeypatch):
    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    p1 = SismoProvider()
    p1.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    p1.remove_channel("G", "SSB", "00", "HHZ")
    p2 = SismoProvider()
    assert "G/SSB/00.HHZ" not in p2.flat_inventory.datasets


def test_get_data_accepts_numpy_datetime64_and_float(provider, fake_stream):
    import numpy as np
    provider.add_channel(
        network="G", station="SSB", location="00", channel="HHZ",
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0, routing="iris-federator",
    )
    uid = "G/SSB/00.HHZ/waveform"
    t0_np = np.datetime64("2026-01-01T00:00:00")
    t1_float = datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc).timestamp()
    with patch("sciqlop_sismo.worker.fetch_stream", return_value=fake_stream):
        var = provider.get_data(uid, t0_np, t1_float)
    assert isinstance(var, SpeasyVariable)


def _channel_kw(**overrides):
    kw = dict(
        network="G",
        station="SSB",
        location="00",
        channel="HHZ",
        start_date=_utc(2020, 1, 1),
        stop_date=_utc(2030, 1, 1),
        sampling_rate_hz=100.0,
        routing="iris-federator",
    )
    kw.update(overrides)
    return kw


def test_persisted_channels_reregister_live_products_on_startup(tmp_path, monkeypatch):
    """Channels in inventory.yaml get all three live VPs on provider build."""
    from sciqlop_sismo.virtual_products import KIND_PATHS

    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    first = SismoProvider(vp_factory=lambda *a, **k: object())
    first.add_channel(**_channel_kw())
    prefix = "sismo/G/SSB/00.HHZ/"
    assert {p for p in first._virtual_products if p.startswith(prefix)} == {
        prefix + k for k in KIND_PATHS
    }

    calls = []

    def counting_factory(path, *a, **k):
        calls.append(path)
        return object()

    second = SismoProvider(vp_factory=counting_factory)
    assert {p for p in second._virtual_products if p.startswith(prefix)} == {
        prefix + k for k in KIND_PATHS
    }
    assert sorted(calls) == sorted(prefix + k for k in KIND_PATHS)


def test_live_reregistration_is_idempotent(tmp_path, monkeypatch):
    """Double registration (add + inventory rebuild) must not duplicate VPs."""
    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    calls = []

    def counting_factory(path, *a, **k):
        calls.append(path)
        return object()

    p = SismoProvider(vp_factory=counting_factory)
    p.add_channel(**_channel_kw())
    p.add_channel(**_channel_kw())
    p.update_inventory()
    prefix = "sismo/G/SSB/00.HHZ/"
    assert sorted(calls) == sorted(
        prefix + k for k in ("waveform", "raw", "spectrogram")
    )
    assert len({c for c in calls}) == 3


def test_a_running_station_added_again_keeps_its_products(tmp_path, monkeypatch):
    """It has no end date: it is added with the current time as its end, another one at each click."""
    monkeypatch.setenv("SCIQLOP_SISMO_INVENTORY_DIR", str(tmp_path))
    calls = []
    SismoProvider(vp_factory=lambda *a, **k: object()).add_channel(**_channel_kw(stop_date=_utc(2026, 1, 1)))

    p = SismoProvider(vp_factory=lambda path, *a, **k: calls.append(path) or object())
    assert len(calls) == 3
    p.add_channel(**_channel_kw(stop_date=_utc(2026, 1, 2)))
    assert len(calls) == 3
    assert p.channels()[0]["stop_date"].startswith("2026-01-02")
    p.add_channel(**_channel_kw(stop_date=_utc(2026, 1, 3), routing="eida-routing"))
    assert len(calls) == 6


def test_get_data_corrupt_local_file_says_which_file(tmp_path, provider):
    fp = tmp_path / "corrupt.mseed"
    fp.write_bytes(b"this is not a miniseed file" * 100)
    provider.add_channel_from_local(ChannelInfo(
        network="XX", station="LOC", location="00", channel="HHZ", sampling_rate_hz=100.0,
        start_date=_utc(2020, 1, 1), stop_date=_utc(2030, 1, 1), routing="local:deadbeef", path=fp))
    with pytest.raises(ValueError, match="corrupt.mseed"):
        provider.get_data("XX/LOC/00.HHZ/waveform", _utc(2026, 1, 1), _utc(2026, 1, 1, 0, 1))
