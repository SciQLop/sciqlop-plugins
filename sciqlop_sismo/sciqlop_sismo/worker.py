"""Worker-safe sismo fetch/process callbacks for out-of-process virtual products.

Snapshot policy (explicit): the live callback captures only plain data —
the NSLC tuple, kind, routing, sampling rate, an absolutized local path,
and frozen bandpass/timeout floats. It never captures the SismoProvider,
Qt objects, or SciQLop virtual products, so it survives pickling into
SciQLop's worker process.

The worker never re-reads `inventory.yaml`: channel add/remove
re-registers (or drops) the virtual products in-process, so a worker
invocation always runs against the snapshot frozen at registration time.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from speasy.core.cache import Cacheable
from speasy.products.variable import SpeasyVariable

from .fdsn_client import fetch_stream, is_router
from .process import default_pipeline, remove_sensitivity
from .response import margin, remove_response, trimmed
from .stream_to_variable import (
    empty_variable,
    spectrogram_from_stream,
    stream_to_speasy_variable,
    variable_to_stream,
)

log = logging.getLogger(__name__)

KINDS = ("waveform", "raw", "spectrogram")


def raw_cache_key(dataset_uid: str, routing: str) -> str:
    """Range-cache product key for one channel + routing.

    Speasy's default cache entry name ignores extra kwargs, so the routing
    must be folded into the `product` string itself — otherwise changing a
    channel's routing reuses the previous route's cached fragments. The kind
    stays out of the key so raw/waveform/spectrogram of one channel+routing
    share a single fetch. Shared with `provider.py` (same function object).

    Up to 0.4.4 a data centre that was down behind a router got its hours cached as empty
    for good: "/2" leaves those entries behind.
    """
    route = f"{routing}/2" if is_router(routing) else routing
    digest = hashlib.sha256(route.encode("utf-8")).hexdigest()[:8]
    return f"{dataset_uid}#routing={digest}"


_fetch_locks_guard = threading.Lock()
_fetch_locks: dict[str, threading.Lock] = {}


def _fetch_lock_for(dataset_uid: str) -> threading.Lock:
    """One lock per channel so concurrent in-process requests for the same
    dataset never duplicate a live fetch.

    Per-process only: each out-of-process worker has its own lock table, so
    this provides no cross-process exclusion — cross-process dedup comes
    from the shared speasy disk cache underneath `_cached_raw_counts`."""
    with _fetch_locks_guard:
        return _fetch_locks.setdefault(dataset_uid, threading.Lock())


CACHE_MARGINS = 1.2
FRAGMENT = timedelta(hours=1)
# simplify: one fixed archive latency for every network; some lag far longer.
# Upgrade path: per-routing latency, or a short cache lifetime for recent fragments.
ARCHIVE_LATENCY = timedelta(hours=2)


def is_settled(start: datetime, stop: datetime, now: Optional[datetime] = None) -> bool:
    """True when every hour fragment Speasy fetches for `[start, stop]` lies far
    enough in the past that the archive has it all, so caching it (even as
    empty) is final. Bounds Speasy's margin padding plus hour rounding."""
    now = now or datetime.now(tz=timezone.utc)
    padded_stop = stop + (stop - start) * (CACHE_MARGINS - 1) + FRAGMENT
    return padded_stop < now - ARCHIVE_LATENCY


def fetch_raw_counts(nslc, start_time, stop_time, *, routing, timeout_s) -> Optional[SpeasyVariable]:
    """Raw counts for one channel. An empty variable means a server said there is no
    data: Speasy caches it. None means nobody could say (see `fetch_stream`): it is not
    cached, so the next request asks again."""
    from obspy.clients.fdsn.header import FDSNNoDataException

    channel = tuple(nslc)[3]
    try:
        stream = fetch_stream(
            tuple(nslc), start_time, stop_time,
            routing=routing, timeout=timeout_s, allow_empty=True,
        )
    except FDSNNoDataException:
        return empty_variable(channel=channel, units="counts")
    if len(stream) == 0:
        return None if is_router(routing) else empty_variable(channel=channel, units="counts")
    return stream_to_speasy_variable(stream, channel=channel, units="counts")


class _RawCountsCache:
    """Method-style holder so speasy's `Cacheable` (which wraps
    `(self, product, start_time, stop_time, ...)`) keeps its range-aware
    fragment behavior. One module-level instance; never pickled — the
    worker process re-imports this module fresh."""

    @Cacheable(prefix="sismo", fragment_hours=lambda product: 1, cache_margins=CACHE_MARGINS)
    def raw_counts(
        self, product, start_time, stop_time, *, nslc, routing, timeout_s
    ) -> SpeasyVariable:
        """Range-aware-cached raw counts for one channel (dataset uid `product`)."""
        return fetch_raw_counts(nslc, start_time, stop_time, routing=routing, timeout_s=timeout_s)


_RAW_COUNTS = _RawCountsCache()


def read_local(path: Optional[str]):
    """Read a local file, or say which file could not be read."""
    if not path or not Path(path).is_file():
        raise FileNotFoundError(f"local file not found: {path}")
    from .local_files import read_waveforms

    try:
        return read_waveforms(Path(path))
    except Exception as exc:  # noqa: BLE001 — ObsPy raises anything on a damaged file
        raise ValueError(f"cannot read local file {path}: {exc}") from exc


UNIT_LABELS = {"M/S": "m/s", "M/S**2": "m/s²", "M": "m", "PA": "Pa"}


def physical_units(sensitivity: Optional[float], input_units: Optional[str]) -> str:
    """Units of a channel's processed samples: counts as long as its sensitivity is unknown."""
    if not sensitivity or not input_units:
        return "counts"
    return UNIT_LABELS.get(input_units.upper(), input_units)


def _as_product(processed, *, kind: str, channel: str, units: str) -> SpeasyVariable:
    if kind == "waveform":
        return stream_to_speasy_variable(processed, channel=channel, units=units)
    if kind == "spectrogram":
        return spectrogram_from_stream(processed, channel=channel, units=units)
    raise ValueError(f"unknown kind: {kind!r}")


def derive_product(stream, *, kind: str, channel: str, band: tuple[float, float],
                   sensitivity: Optional[float] = None,
                   input_units: Optional[str] = None) -> SpeasyVariable:
    """One kind of product from a channel's raw counts."""
    if kind == "raw":
        return stream_to_speasy_variable(stream, channel=channel, units="counts")
    fmin, fmax = sorted(band)
    processed = default_pipeline(stream, fmin=fmin, fmax=fmax)
    units = physical_units(sensitivity, input_units)
    if units != "counts":
        processed = remove_sensitivity(processed, sensitivity)
    return _as_product(processed, kind=kind, channel=channel, units=units)


def _fully_corrected_product(start: datetime, stop: datetime, *, nslc, kind: str, band, units: str,
                             read, routing: str, timeout_s: float) -> Optional[SpeasyVariable]:
    """Like `derive_product`, with the full instrument response removed."""
    fmin, fmax = sorted(band)
    around = margin(stop - start, fmin)
    stream = read(start - around, stop + around)
    if not stream:
        return None
    motion = remove_response(stream, nslc, (fmin, fmax), routing=routing, timeout_s=timeout_s)
    processed = trimmed(default_pipeline(motion, fmin=fmin, fmax=fmax), start, stop)
    return _as_product(processed, kind=kind, channel=nslc[3], units=units) if processed else None


def _raw_stream(nslc, start, stop, *, routing, sampling_rate_hz, path, fetch_timeout_s):
    if routing.startswith("local:"):
        return read_local(path)
    cache_key = raw_cache_key(f"{nslc[0]}/{nslc[1]}/{nslc[2]}.{nslc[3]}", routing)
    with _fetch_lock_for(cache_key):
        counts = _RAW_COUNTS.raw_counts(
            cache_key, start, stop, nslc=nslc, routing=routing, timeout_s=fetch_timeout_s,
            disable_cache=not is_settled(start, stop),
        )
    return None if counts is None else variable_to_stream(counts, nslc, float(sampling_rate_hz))


def sismo_worker_callback(
    start: float,
    stop: float,
    *,
    nslc,
    kind: str,
    routing: str,
    sampling_rate_hz: float,
    path: Optional[str],
    bandpass_min_hz: float,
    bandpass_max_hz: float,
    fetch_timeout_s: float,
    sensitivity: Optional[float] = None,
    input_units: Optional[str] = None,
    full_response: bool = False,
) -> Optional[SpeasyVariable]:
    """Module-level `(start, stop) → SpeasyVariable | None` worker callback.

    All keyword arguments are plain picklable data frozen at registration.
    Fetches the cached raw stream once per channel, then branches into
    raw/waveform/spectrogram without refetching. None means there is no data; a failure
    raises, and SciQLop shows it on the plot.
    """
    t0 = datetime.fromtimestamp(float(start), tz=timezone.utc)
    t1 = datetime.fromtimestamp(float(stop), tz=timezone.utc)
    nslc = tuple(nslc)
    band = (float(bandpass_min_hz), float(bandpass_max_hz))

    def read(first, last):
        return _raw_stream(nslc, first, last, routing=routing, sampling_rate_hz=sampling_rate_hz,
                           path=path, fetch_timeout_s=fetch_timeout_s)

    if full_response:
        return _fully_corrected_product(
            t0, t1, nslc=nslc, kind=kind, band=band, units=physical_units(sensitivity, input_units),
            read=read, routing=routing, timeout_s=fetch_timeout_s)
    stream = read(t0, t1)
    if not stream:
        return None
    return derive_product(stream, kind=kind, channel=nslc[3], band=band,
                          sensitivity=sensitivity, input_units=input_units)
