"""Translate ObsPy Streams to SpeasyVariable.

Pure functions. No Qt, no Speasy provider, no network. The output is
ready to drop onto a SciQLop panel (the provider exposes these
variables through `get_data`).
"""
from __future__ import annotations

import numpy as np
from obspy import Stream
from scipy.signal import spectrogram as _scipy_spectrogram
from speasy.core.data_containers import DataContainer, VariableAxis, VariableTimeAxis
from speasy.products.variable import SpeasyVariable


def variable_to_stream(
    variable: SpeasyVariable, nslc: tuple[str, str, str, str], sampling_rate_hz: float
) -> Stream:
    """Rebuild an `obspy.Stream` from a raw-counts `SpeasyVariable`, one trace per run
    of samples without a gap (a time jump or NaNs), each starting at its own time.

    Inverse of `stream_to_speasy_variable`. Used to re-derive processed/spectrogram
    products from the cached raw-counts fetch without touching the network — the
    pipeline then runs on the assembled full window, so no fragment-boundary
    filter/STFT seams are introduced, and never across a gap.
    """
    from obspy import Trace, UTCDateTime

    net, sta, loc, chan = nslc
    data = np.asarray(variable.values, dtype=np.float64).reshape(-1)
    times_ns = variable.time.astype("datetime64[ns]").astype(np.int64)
    valid = np.isfinite(data)
    step_ns = 1e9 / float(sampling_rate_hz)
    breaks = np.flatnonzero((np.diff(times_ns) > 1.5 * step_ns) | (valid[1:] != valid[:-1])) + 1
    header = {"network": net, "station": sta, "location": loc, "channel": chan,
              "sampling_rate": float(sampling_rate_hz)}
    return Stream([Trace(data=data[run], header={**header, "starttime": UTCDateTime(times_ns[run[0]] / 1e9)})
                   for run in np.split(np.arange(len(data)), breaks) if len(run) and valid[run[0]]])


def _merged_trace(stream: Stream, channel: str):
    """A gapped FDSN fetch comes as several traces: keeping only the first dropped the
    rest, and the fragment cache then trimmed the whole window away."""
    traces = stream.select(channel=channel)
    if len(traces) == 0:
        raise KeyError(f"channel {channel!r} not found in stream")
    return traces.copy().merge(method=1, fill_value=None)[0]


def _trace_time_axis(tr) -> VariableTimeAxis:
    n = tr.stats.npts
    dt = tr.stats.delta
    start_ns = int(tr.stats.starttime.timestamp * 1e9)
    step_ns = int(round(dt * 1e9))
    epochs_ns = start_ns + np.arange(n, dtype=np.int64) * step_ns
    return VariableTimeAxis(values=epochs_ns.astype("datetime64[ns]"))


def stream_to_speasy_variable(
    stream: Stream, channel: str, units: str
) -> SpeasyVariable:
    """Convert one channel of a Stream to a 1-D `SpeasyVariable`. All its traces are
    merged onto one time grid; gaps between them become NaN."""
    tr = _merged_trace(stream, channel)
    nslc = ".".join(
        (tr.stats.network, tr.stats.station, tr.stats.location, tr.stats.channel)
    )
    time_axis = _trace_time_axis(tr)
    values = DataContainer(
        values=np.ma.filled(np.ma.asarray(tr.data, dtype=np.float64), np.nan).reshape(-1, 1),
        meta={"UNITS": units},
        name=nslc,
    )
    return SpeasyVariable(axes=[time_axis], values=values, columns=[channel])


def empty_variable(channel: str, units: str) -> SpeasyVariable:
    """A zero-sample 1-D variable: the "sure there is no data" answer."""
    time_axis = VariableTimeAxis(values=np.array([], dtype="datetime64[ns]"))
    values = DataContainer(values=np.empty((0, 1)), meta={"UNITS": units}, name=channel)
    return SpeasyVariable(axes=[time_axis], values=values, columns=[channel])


def _channel_pieces(stream: Stream, channel: str) -> list:
    """The channel's traces in time order: one per run of samples without a gap."""
    pieces = sorted(stream.select(channel=channel), key=lambda tr: tr.stats.starttime)
    if not pieces:
        raise KeyError(f"channel {channel!r} not found in stream")
    return pieces


def _power_db(tr, nperseg: int, noverlap: int):
    """(times, frequencies, power) of one gapless trace. No power at all is NaN: its
    logarithm would stretch the colour scale down to -3000 dB."""
    freqs, t_rel, power = _scipy_spectrogram(
        tr.data.astype(np.float64), fs=float(tr.stats.sampling_rate),
        window="hann",  # SciPy's default leaks the strong low frequencies as stripes over the high ones
        nperseg=nperseg, noverlap=noverlap, scaling="density", mode="psd",
    )
    epochs_ns = int(tr.stats.starttime.timestamp * 1e9) + (t_rel * 1e9).astype(np.int64)
    return epochs_ns, freqs, 10.0 * np.log10(np.where(power > 0, power, np.nan)).T


def spectrogram_from_stream(
    stream: Stream,
    channel: str,
    nperseg: int = 256,
    noverlap: int = 128,
    units: str = "counts",
) -> SpeasyVariable:
    """STFT power spectrogram of one channel: axis[0] = time, axis[1] = frequency (Hz),
    values in dB (10·log10). Each gapless piece is transformed on its own, and one too
    short to fill a single STFT window is left out."""
    pieces = _channel_pieces(stream, channel)
    nperseg = min(nperseg, max(tr.stats.npts for tr in pieces))
    parts = [_power_db(tr, nperseg, min(noverlap, nperseg // 2))
             for tr in pieces if tr.stats.npts >= nperseg]
    epochs_ns = np.concatenate([times for times, _, _ in parts])
    values = DataContainer(
        values=np.concatenate([power for _, _, power in parts]),
        meta={"UNITS": power_units(units)},
        name=f"{pieces[0].id}.spectrogram",
    )
    freq_axis = VariableAxis(name="frequency", values=parts[0][1].astype(np.float64), meta={"UNITS": "Hz"})
    return SpeasyVariable(axes=[VariableTimeAxis(values=epochs_ns.astype("datetime64[ns]")), freq_axis],
                          values=values, columns=[channel])


def power_units(units: str) -> str:
    return f"dB re ({units})²/Hz"
