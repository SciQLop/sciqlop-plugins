"""Minimal seismic preprocessing.

Pure functions that take an `obspy.Stream` and return a NEW
`Stream` — they never mutate the input. Compositions are explicit
(see `default_pipeline`). No Qt, no Speasy, no network.
"""
from __future__ import annotations

from obspy import Stream


def detrend(stream: Stream, type: str = "demean") -> Stream:
    """Remove the mean (or linear trend) from every trace.

    `type` is forwarded to `obspy.Trace.detrend` — typical values:
    `"demean"`, `"linear"`, `"polynomial"`. Default `"demean"` is
    sufficient for casual inspection; users who care about long-period
    drift should pass `"linear"`.
    """
    out = stream.copy()
    for tr in out:
        tr.detrend(type=type)
    return out


def bandpass(stream: Stream, fmin: float, fmax: float, corners: int = 4) -> Stream:
    """Zero-phase Butterworth bandpass on every trace."""
    out = stream.copy()
    for tr in out:
        tr.filter("bandpass", freqmin=fmin, freqmax=fmax, corners=corners, zerophase=True)
    return out


def default_pipeline(stream: Stream, fmin: float, fmax: float) -> Stream:
    """Demean + bandpass."""
    return bandpass(detrend(stream, type="demean"), fmin=fmin, fmax=fmax)


def remove_sensitivity(stream: Stream, sensitivity: float) -> Stream:
    """Counts → the instrument's input units.

    simplify: one number for the whole band, right where the instrument response is flat.
    Upgrade path: `Stream.remove_response` with the full StationXML response."""
    out = stream.copy()
    for tr in out:
        tr.data = tr.data / sensitivity
    return out
