"""Continuous (per source-channel) virtual products.

Each `ContinuousSource` is registered as one `VirtualProductType.Spectrogram`
virtual product whose callback fetches whatever files cover the requested
`(start, stop)` on demand:

  1. `Fido.search(Time(start, stop), *attrs)` — radiospectra clients are
     registered via `radiospectra.net` (see fetch.py).
  2. Download missing files (re-uses the same on-disk cache as the dock).
  3. Parse + convert each file via `_open_and_convert` (Speasy disk cache).
  4. Concatenate along the time axis into a single `SpeasyVariable`.

The callback runs on SciQLop's data thread (not the GUI thread), so the
synchronous Fido.search/fetch path is acceptable — only the first visit
to a time window pays the network cost; cache hits are instant.

Per-channel streams (one station + focus code, e.g. e-CALLISTO/RSTN) are built
on demand by the dock via `make_stream_source`, which keys each stream by
station + channel and filters the search results accordingly. The CONTINUOUS_SOURCES
registry below holds sources registered at load time: EOVSA (single-channel) and
ILOFAR (pre-split into its two polarisation channels, X and Y — see streams.py's
STREAM_RULES for why ILOFAR needs a channel filter at all).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional

import numpy as np

from .fetch import (
    _cache_path_for, _format_time_for_fido, _row_field, _run_fido_search, download_rows,
)
from .plot import frequency_signature, spectrogram_metadata
from .streams import StreamIdentity, rule_for, stream_fido_attrs
from .background import BgMode, BgQ, BgWindow, apply_background
from .tracing_compat import zone, counter

log = logging.getLogger(__name__)


def _filter_rows_for_stream(rows: list, source: "ContinuousSource") -> list:
    """Client-side station + channel filter. Server-side station filtering
    (radiospectra.net.Observatory) narrows eCALLISTO already; this guarantees
    correctness for every instrument and never folds two channels together.

    Case-insensitive on purpose: eCALLISTO's own client normalizes the
    "Observatory" field to upper-case only when a search is scoped by
    Observatory(...) (as every stream re-fetch is) -- an unscoped search
    (what populates the dock's results table for the initial drag, and
    therefore what `source.station` is captured from) can return a
    different case for the exact same station. A case-sensitive compare
    here silently filtered out every re-fetched row for any station whose
    display name wasn't already all-uppercase, leaving the stream
    permanently empty."""
    if source.station:
        target = source.station.upper()
        rows = [r for r in rows if _row_field(r, "Observatory").upper() == target]
    if source.channel_column and source.channel_value:
        target = source.channel_value.upper()
        rows = [r for r in rows
                if _row_field(r, source.channel_column).upper() == target]
    return rows


def _frequency_signature_safe(variable):
    try:
        return frequency_signature(variable)
    except Exception:  # noqa: BLE001 — unkeyable variable never matches
        return None


@dataclass(frozen=True)
class ContinuousSource:
    """One entry in the continuous-source registry.

    `attrs_factory` returns the `sunpy.net.attrs` list (excluding `a.Time`,
    which we add per call) — lazy because sunpy/radiospectra imports are
    slow and should only fire when SciQLop actually drags a product onto
    a panel.

    `static_meta` is the ISTP-ish metadata dict surfaced on the product-
    tree node and used by RichEasySpectrogram.plot_hints (pre-fetch).
    Frequency-axis and color-axis units typically come from the parsed
    SpeasyVariable via plot_hints_from_variable (post-fetch), so this is
    intentionally minimal: just DISPLAY_TYPE, SCALETYP, description, and
    a provider tag for tooltips.
    """

    vp_path: str
    label: str
    attrs_factory: Callable[[], list]
    static_meta: dict = field(default_factory=dict)
    # Per-channel stream filters (empty/None = whole-source, e.g. EOVSA):
    station: str = ""                       # client-side Observatory-column filter
    channel_column: str | None = None       # Fido column for the channel token
    channel_value: str = ""                 # required value in channel_column
    freq_signature: tuple | None = None     # post-parse frequency-grid filter
    # Deterministic key for the per-day search cache. Must encode exactly what
    # the search actually scopes on (instrument + server-side Observatory), so
    # identical searches share an entry and different ones never collide. Falls
    # back to vp_path when unset.
    search_signature: str = ""


def _attrs_eovsa() -> list:
    from sunpy.net import attrs as a
    return [a.Instrument("EOVSA")]


def _attrs_ilofar() -> list:
    from sunpy.net import attrs as a
    return [a.Instrument("ILOFAR")]


# PSP/FIELDS RFS L3 (LFR + HFR) is served via the curated catalog
# (radio/PSP/FIELDS/RFS_*/...) sourced from CDAWeb — calibrated PSD flux
# with a real frequency axis, strictly better than the raw radiospectra
# files we'd fetch here. Don't add a continuous PSP RFS VP back without
# also dropping the catalog entry.

_EOVSA_META = spectrogram_metadata("EOVSA solar microwave dynamic spectrum (1-18 GHz)",
                                   "radiospectra", freq_unit="GHz", SCALETYP="log")


def _ilofar_meta(pol: str) -> dict:
    return spectrogram_metadata(
        f"ILOFAR mode 357 BST dynamic spectrum, {pol} polarisation (10-240 MHz)",
        "radiospectra", SCALETYP="log")


def make_stream_source(identity, freq_signature) -> ContinuousSource:
    """Build a per-channel streaming source from a dock-fetched group's identity
    (`sciqlop_radio.streams.StreamIdentity`) and its reference frequency grid."""
    rule = rule_for(identity.source_key)
    # The search scopes on instrument + (server-side Observatory only). Focus
    # code is a client-side filter, so streams differing only in focus code at
    # one station share a day's cached search.
    server_station = identity.station if rule.server_side else ""
    return ContinuousSource(
        vp_path=identity.vp_path,
        label=identity.display_name,
        attrs_factory=lambda: stream_fido_attrs(identity),
        station=identity.station if rule.per_station else "",
        channel_column=rule.channel_column,
        channel_value=identity.channel,
        freq_signature=freq_signature,
        static_meta=spectrogram_metadata(f"{identity.display_name} dynamic spectrum",
                                         "radiospectra", freq_unit=rule.freq_unit),
        search_signature=f"{identity.instrument}|{server_station}",
    )


def _ilofar_source(pol: str) -> ContinuousSource:
    """Derived from the same StreamIdentity the dock builds for an I-LOFAR row:
    the registered VP and that stream are one product, so there is one
    definition. Only the pre-fetch plot-hints metadata is added on top."""
    return replace(
        make_stream_source(
            StreamIdentity(source_key="ilofar", instrument="ILOFAR",
                           path_name="I-LOFAR", channel=pol),
            freq_signature=None),
        static_meta=_ilofar_meta(pol),
    )


CONTINUOUS_SOURCES: list[ContinuousSource] = [
    ContinuousSource(
        vp_path="radio/EOVSA",
        label="EOVSA",
        attrs_factory=_attrs_eovsa,
        static_meta=_EOVSA_META,
        search_signature="EOVSA",
    ),
    # I-LOFAR ships one file per polarisation (X/Y linear) for every
    # timestamp — see radiospectra's ILOFARMode357Client "Polarisation"
    # column. Two registry entries, one per channel, share a day's cached
    # Fido search (same search_signature) but each's channel_column filter
    # (below) keeps it from fetching the other's files.
    _ilofar_source("X"),
    _ilofar_source("Y"),
]


# ---------------------------------------------------------------------------
# Day-bucketed deterministic search cache
# ---------------------------------------------------------------------------

_SEARCH_CACHE_TTL_S = 6 * 3600  # short enough that on-disk eviction self-heals fast
_RECENT_DAY_TTL_S = 600  # archives still receive files of today and yesterday


def _search_ttl(day: datetime) -> int:
    is_recent = datetime.now(tz=timezone.utc) - day < timedelta(days=2)
    return _RECENT_DAY_TTL_S if is_recent else _SEARCH_CACHE_TTL_S


def _utc_days(t0: datetime, t1: datetime) -> List[datetime]:
    """Whole-UTC-day bucket starts covering [t0, t1]. Deterministic in the
    calendar days spanned (not the intra-day offset), so panning within a day
    reuses the same cache entries."""
    day = t0.replace(hour=0, minute=0, second=0, microsecond=0)
    out: list[datetime] = []
    while day < t1:
        out.append(day)
        day += timedelta(days=1)
    return out or [day]  # degenerate t0 == t1 → the containing day


def _search_signature(source: "ContinuousSource") -> str:
    return source.search_signature or source.vp_path


def _search_cache_key(source: "ContinuousSource", day: datetime) -> str:
    return f"sciqlop_radio/search/{_search_signature(source)}/{day.date().isoformat()}"


def _parse_start_epoch(value: str) -> Optional[float]:
    """Best-effort parse of a Fido 'Start Time' value to epoch seconds; None if
    unparseable (such rows are never trimmed — we keep them to be safe)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _row_to_dict(row: Any, source: "ContinuousSource") -> dict:
    """Picklable projection of a Fido row carrying exactly what the callback
    needs downstream: url (download + disk path), the station/channel columns
    (client-side filtering) and Start Time (window trimming)."""
    out = {
        "url": _row_field(row, "url"),
        "Observatory": _row_field(row, "Observatory"),
        "Start Time": _row_field(row, "Start Time"),
    }
    if source.channel_column:
        out[source.channel_column] = _row_field(row, source.channel_column)
    return out


def _dedup_by_url(rows: list) -> list:
    seen: set = set()
    out: list = []
    for row in rows:
        url = _row_field(row, "url")
        if url and url in seen:
            continue
        if url:
            seen.add(url)
        out.append(row)
    return out


def _all_files_on_disk(rows: list, cache_dir: Path) -> bool:
    return all(_cache_path_for(r, cache_dir).exists() for r in rows)


def _cache_entry_matches_schema(rows: list, source: "ContinuousSource") -> bool:
    """A cached day's row-dicts only carry the columns their writer's
    `source.channel_column` asked for (see `_row_to_dict`). If a source
    later gains a `channel_column` it didn't have when an entry was
    written (or shares a cache key with one that never set it), the old
    dicts silently lack the field `_filter_rows_for_stream` needs — every
    row then fails the filter and the product goes permanently empty
    until the entry expires. Treat that mismatch as a cache miss."""
    if not source.channel_column:
        return True
    return all(source.channel_column in row for row in rows)


_search_locks: dict = {}
_search_locks_guard = threading.Lock()


def _search_lock_for(key: str) -> threading.Lock:
    """One lock per cache key, so unrelated (source, day) searches never
    block each other. SciQLop dispatches the continuous-VP callback on a
    Qt-managed worker-thread pool, so the same key can be requested by two
    threads at once (e.g. the same source shown on two plots) — Speasy's
    disk cache has no in-flight dedup for the raw get/add primitives used
    here, so we guard it ourselves rather than duplicate the live search."""
    with _search_locks_guard:
        return _search_locks.setdefault(key, threading.Lock())


def _fido_search_day_cached(day: datetime, source: "ContinuousSource", cache_dir: Path) -> list:
    """Return the rows for one whole UTC day, hitting the disk-backed day cache.

    Cache HIT (every cached file still on disk, and the cached rows carry
    whatever column this source filters on) → return the picklable
    row-dicts. Otherwise run the live search (`_fido_search`, which tests patch),
    refresh the cache, and return the real Fido rows so missing files can be
    downloaded. A per-key lock serializes concurrent misses on the same
    (source, day) so only one thread ever hits the network."""
    from speasy.core.cache import add_item, get_item

    def _usable(rows):
        return (rows is not None and _all_files_on_disk(rows, cache_dir)
                and _cache_entry_matches_schema(rows, source))

    key = _search_cache_key(source, day)
    cached = get_item(key)
    if _usable(cached):
        return cached
    with _search_lock_for(key):
        cached = get_item(key)
        if _usable(cached):
            return cached
        rows = _fido_search(day, day + timedelta(days=1), source)
        add_item(key, [_row_to_dict(r, source) for r in rows], _search_ttl(day))
        return rows


def _rows_overlapping(rows: list, t0: datetime, t1: datetime) -> list:
    """Trim a full-day row list to files overlapping [t0, t1]. A file's coverage
    is approximated as [start, next *distinct* start); the last one extends to
    t1. Rows without a parseable Start Time are always kept.

    Coverage runs to the next distinct start — not to the next row's start —
    because this runs before `_filter_rows_for_stream`, on a row list that
    still holds every channel of the instrument. I-LOFAR ships one file per
    polarisation under the same Start Time, so pairing each row with its
    immediate neighbour gave all but the last of each same-timestamp group a
    zero-width coverage, dropping them for any window starting after that
    timestamp: the X VP lost the file containing the window's start and its
    spectrogram only began at the next file."""
    epoch0, epoch1 = t0.timestamp(), t1.timestamp()
    timed: list[tuple[float, Any]] = []
    keep: list = []
    for row in rows:
        start = _parse_start_epoch(_row_field(row, "Start Time"))
        if start is None:
            keep.append(row)
        else:
            timed.append((start, row))
    starts = sorted({start for start, _ in timed})
    ends = {start: (starts[i + 1] if i + 1 < len(starts) else epoch1)
            for i, start in enumerate(starts)}
    keep.extend(row for start, row in timed
                if start < epoch1 and ends[start] > epoch0)
    return keep


def _search_rows_for_window(t0: datetime, t1: datetime, source: "ContinuousSource",
                            cache_dir: Path) -> list:
    """Day-bucketed, cache-backed replacement for a single windowed Fido.search.
    Searches each spanned UTC day (cached), dedups, and trims to the window."""
    rows: list = []
    for day in _utc_days(t0, t1):
        rows.extend(_fido_search_day_cached(day, source, cache_dir))
    return _rows_overlapping(_dedup_by_url(rows), t0, t1)


def _fido_search(t0: datetime, t1: datetime, source: ContinuousSource) -> list:
    import radiospectra.net  # noqa: F401 — registers RFS/eCALLISTO/EOVSA/ILOFAR/RSTN
    from sunpy.net import attrs as a
    return _run_fido_search([a.Time(_format_time_for_fido(t0), _format_time_for_fido(t1)),
                             *source.attrs_factory()])


def _fetch_paths(rows: Iterable[Any], cache_dir: Path) -> List[Path]:
    """The files of `rows`, downloading the missing ones. Raises when none could be had."""
    from .settings import RadioSettings
    settings = RadioSettings()
    paths, failures = download_rows(rows, cache_dir, settings.download_timeout_s,
                                    settings.parallel_downloads)
    for name, error in failures:
        log.warning("continuous: download failed for %s: %s", name, error)
    if failures and not paths:
        raise RuntimeError(_all_failed("downloaded", failures))
    return paths


def _all_failed(what: str, failures: list) -> str:
    name, error = failures[-1]
    return f"None of the {len(failures)} file(s) could be {what}; {name}: {error}"


def _on_one_frequency_grid(variables: list, preferred: tuple) -> list:
    """The variables that have the `preferred` frequencies, else the most common ones: a station
    changes its frequencies over the years, and `preferred` comes from the files plotted before."""
    signatures = [_frequency_signature_safe(v) for v in variables]
    known = [s for s in signatures if s is not None]
    if not known:
        return []
    kept = preferred if preferred in known else Counter(known).most_common(1)[0][0]
    return [v for v, signature in zip(variables, signatures) if signature == kept]


def _concat_spectrograms(variables: list):
    """Concatenate a list of 2-D SpeasyVariables along the time axis.

    Assumes a shared frequency grid (PSP/RFS receiver mode is fixed within a
    source-channel; EOVSA + ILOFAR are also single-grid). Variables with
    a divergent shape are skipped — that's safer than producing a garbled
    colormap.
    """
    from speasy.core.data_containers import DataContainer, VariableTimeAxis
    from speasy.products.variable import SpeasyVariable

    if not variables:
        return None
    variables = sorted(variables, key=lambda v: v.time[0])
    ref = variables[0]
    ref_n_freq = ref.values.shape[1]
    kept = [v for v in variables if v.values.shape[1] == ref_n_freq]
    skipped = len(variables) - len(kept)
    if skipped:
        log.warning("continuous: dropped %d file(s) with mismatched frequency grid", skipped)
    if not kept:
        return None
    if len(kept) == 1:
        return kept[0]
    times = np.concatenate([v.time for v in kept])
    data = np.concatenate([np.asarray(v.values) for v in kept], axis=0)
    time_axis = VariableTimeAxis(values=times.astype("datetime64[ns]"))
    freq_axis = ref.axes[1]
    values = DataContainer(
        values=np.ascontiguousarray(data),
        meta=dict(ref.meta or {}),
        name=ref.name,
    )
    return SpeasyVariable(axes=[time_axis, freq_axis], values=values, columns=ref.columns)


def _build_callback(
    source: ContinuousSource,
    cache_dir: Path,
    open_and_convert: Callable[[Path], Any],
):
    """Return the `(start, stop) → SpeasyVariable | None` callback SciQLop
    will invoke when the user pans/zooms over this product's time range.
    """

    def _callback(start: float, stop: float, bg_mode: BgMode = 'off',
                  bg_window_s: BgWindow = 0.0, bg_q: BgQ = 50.0):
        with zone("sciqlop_radio.continuous.callback", cat="sciqlop_radio",
                 vp_path=source.vp_path):
            t0 = datetime.fromtimestamp(start, tz=timezone.utc)
            t1 = datetime.fromtimestamp(stop, tz=timezone.utc)
            t_search = time.monotonic()
            log.warning(  # WARNING so it shows up in SciQLop's log widget by default
                "continuous(%s): callback fired for [%s .. %s]",
                source.vp_path, t0.isoformat(), t1.isoformat(),
            )
            with zone("sciqlop_radio.continuous.search", cat="sciqlop_radio"):
                rows = _search_rows_for_window(t0, t1, source, cache_dir)
            log.warning(
                "continuous(%s): Fido.search returned %d row(s) in %.1fs",
                source.vp_path, len(rows), time.monotonic() - t_search,
            )
            rows = _filter_rows_for_stream(rows, source)
            if not rows:
                return None

            t_fetch = time.monotonic()
            with zone("sciqlop_radio.continuous.fetch", cat="sciqlop_radio", n_rows=len(rows)):
                paths = _fetch_paths(rows, cache_dir)
            log.warning(
                "continuous(%s): fetched %d/%d file(s) in %.1fs",
                source.vp_path, len(paths), len(rows), time.monotonic() - t_fetch,
            )

            t_parse = time.monotonic()
            variables, unreadable = [], []
            with zone("sciqlop_radio.continuous.parse", cat="sciqlop_radio", n_files=len(paths)):
                for p in paths:
                    try:
                        v = open_and_convert(p)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("continuous(%s): parse failed for %s: %s",
                                    source.vp_path, p.name, exc)
                        unreadable.append((p.name, f"{type(exc).__name__}: {exc}"))
                        continue
                    if v is not None:
                        variables.append(v)
            log.warning(
                "continuous(%s): parsed %d/%d file(s) in %.1fs",
                source.vp_path, len(variables), len(paths), time.monotonic() - t_parse,
            )

            if unreadable and not variables:
                raise RuntimeError(_all_failed("read", unreadable))

            if source.freq_signature is not None:
                variables = _on_one_frequency_grid(variables, source.freq_signature)

            out = _concat_spectrograms(variables)
            out = apply_background(out, mode=bg_mode, window_s=bg_window_s, q=bg_q)
            if out is None:
                log.warning("continuous(%s): no usable data after concat", source.vp_path)
            else:
                log.warning(
                    "continuous(%s): returning SpeasyVariable shape=%s",
                    source.vp_path, tuple(out.values.shape),
                )
                counter("sciqlop_radio.continuous.points", out.values.size, cat="sciqlop_radio")
            return out

    return _callback


@dataclass
class ContinuousRegistration:
    """Live handle on the registered VPs — keeps them alive against GC."""

    vps: dict[str, Any] = field(default_factory=dict)


def _saved_stream_sources(cache_dir: Path) -> list[ContinuousSource]:
    """Streams the dock registered on a previous run (`stream_store.py`),
    turned back into `ContinuousSource`s the same way `make_stream_source`
    builds one live — so a saved panel template can find them again after
    a restart."""
    from .stream_store import load_saved_streams
    saved = load_saved_streams(cache_dir / "streams.json")
    return [make_stream_source(entry.to_identity(), entry.freq_signature_tuple)
            for entry in saved]


def register_continuous_products(
    cache_dir: Path,
    open_and_convert: Callable[[Path], Any],
    *,
    vp_factory: Optional[Callable[..., Any]] = None,
    out_of_process: bool = True,
) -> Optional[ContinuousRegistration]:
    """Register one VP per `ContinuousSource`, plus one per stream the dock
    remembered from a previous run (see `_saved_stream_sources`). Returns
    None when SciQLop's virtual-products API isn't importable (headless
    tests).

    `vp_factory` defaults to `sciqlop_radio.hints.make_rich_vp` so the VPs
    carry the same plot-hints overrides as the catalog. Tests can inject
    a fake.

    `out_of_process` defaults to True: each fetch+convert runs in SciQLop's
    remote worker process instead of the GUI thread."""
    try:
        from SciQLop.user_api.virtual_products import VirtualProductType
    except ImportError as exc:
        log.warning("continuous: SciQLop user_api unavailable: %s", exc)
        return None

    if vp_factory is None:
        from .hints import make_rich_vp
        vp_factory = make_rich_vp

    reg = ContinuousRegistration()
    sources = list(CONTINUOUS_SOURCES) + [
        src for src in _saved_stream_sources(cache_dir)
        if src.vp_path not in {s.vp_path for s in CONTINUOUS_SOURCES}
    ]
    for src in sources:
        cb = _build_callback(src, cache_dir, open_and_convert)
        try:
            vp = vp_factory(src.vp_path, cb, VirtualProductType.Spectrogram,
                             metadata=src.static_meta, out_of_process=out_of_process,
                             display_name=src.label)
        except Exception as exc:  # noqa: BLE001
            log.exception("continuous: vp_factory failed for %s: %s",
                          src.vp_path, exc)
            continue
        reg.vps[src.vp_path] = vp
    return reg
