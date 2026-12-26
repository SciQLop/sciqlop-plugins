"""Adds to each event the solar wind speed that was really measured, and how much of the event was measured."""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from inspect import signature
from typing import Any, Callable, Mapping, Optional

import numpy as np

from .engine import Orbits, attribute_keys, partner_interval, partner_prefix
from .model import Cancelled, Condition, Event, Search, SearchResult, from_epoch
from .orbits import STEP

SPEED_PRODUCTS: Mapping[str, str] = {
    "Earth": "OMNI_COHO1HR_MERGED_MAG_PLASMA/V",
    "Parker Solar Probe": "PSP_COHO1HR_MERGED_MAG_PLASMA/ProtonSpeed",
    "Solar Orbiter": "SOLO_COHO1HR_MERGED_MAG_PLASMA/ProtonSpeed",
    "Stereo-A": "STA_COHO1HR_MERGED_MAG_PLASMA/plasmaSpeed",
    "Stereo-B": "STB_COHO1HR_MERGED_MAG_PLASMA/plasmaSpeed",
    "Helios1": "HELIOS1_COHO1HR_MERGED_MAG_PLASMA/flowSpeed",
    "Helios2": "HELIOS2_COHO1HR_MERGED_MAG_PLASMA/flowSpeed",
    "ULYSSES": "UY_COHO1HR_MERGED_MAG_PLASMA/plasmaFlowSpeed",
    "Voyager_1": "VOYAGER1_COHO1HR_MERGED_MAG_PLASMA/V",
    "Voyager_2": "VOYAGER2_COHO1HR_MERGED_MAG_PLASMA/V",
    "Pioneer10": "PIONEER10_COHO1HR_MERGED_MAG_PLASMA/flowSpeed",
    "Pioneer11": "PIONEER11_COHO1HR_MERGED_MAG_PLASMA/flowSpeed",
}
"""3DView's name of a body, and NASA's hourly merged plasma data for it, on CDAWeb. OMNI is the wind at the Earth."""

@dataclass(frozen=True)
class Instrument:
    name: str
    velocity: str
    """Its product on CDAWeb, a vector in km/s relative to the Sun."""


BACKUPS: Mapping[str, Instrument] = {
    "Parker Solar Probe": Instrument("SPAN-i", "PSP_SWP_SPI_SF00_L3_MOM/VEL_RTN_SUN"),
}
"""Where to look for an event without hourly data. Parker often has none close to the Sun, where SPAN-i works best.

Over three orbits in 2020-2022 the medians agree within 5 % beyond 0.15 au; closer there are few hours to compare."""

_HOUR = 3600.0
_PIECE = 10 * 86400.0
"""Of a download with a point every few seconds, between two looks at the cancel button."""
_FASTEST = 1e5
"""km/s: anything above is a fill value."""
_SILENT = "CDAWeb does not answer"
_STRONGEST = 1e20
"""Anything above is a fill value: Stereo-A has -1e30 where its files say it would be -1e31."""

Samples = tuple[np.ndarray, np.ndarray]
FetchSpeed = Callable[[str, float, float], Optional[Samples]]
"""(body, start, stop) -> epoch seconds and km/s, NaN where not measured, or None when there is nothing."""
Interval = tuple[float, float]
Cancel = Callable[[], bool]


def why(error: Exception) -> str:
    """In words for someone who only wants the data."""
    from speasy.core.exceptions import UnknownProvider  # what Speasy says of CDAWeb when it was down as Speasy started
    from urllib3.exceptions import HTTPError
    if isinstance(error, (ConnectionError, TimeoutError, HTTPError, UnknownProvider)):
        return _SILENT
    return str(error) or repr(error)


def _from_cdaweb(product: str, start: float, stop: float) -> Optional[Samples]:
    """One row per time, whatever the shape of the product."""
    import speasy
    data = speasy.get_data(f"cda/{product}", *(from_epoch(t) for t in (start, stop)))
    if data is None or len(data.time) == 0:
        return None
    known = data.replace_fillval_by_nan(inplace=False, convert_to_float=True)
    values = np.asarray(known.values, dtype=np.float64).reshape(len(data.time), -1)
    return data.time.astype("datetime64[ns]").astype("int64") / 1e9, values


def fetch_field(product: str, start: float, stop: float) -> Optional[Samples]:
    """Epoch seconds and components, NaN where not measured."""
    field = _from_cdaweb(product, start, stop)
    if field is None:
        return None
    times, values = field
    return times, np.where(np.abs(values) < _STRONGEST, values, np.nan)


def fetch_speed(body: str, start: float, stop: float) -> Optional[Samples]:
    speed = _from_cdaweb(SPEED_PRODUCTS[body], start, stop)
    if speed is None:
        return None
    times, values = speed
    return times, np.where(values[:, 0] > 0, values[:, 0], np.nan)


def _hourly(times: np.ndarray, speeds: np.ndarray) -> Samples:
    """The median of each hour that has data, at the middle of the hour."""
    known = np.isfinite(speeds)
    order = np.argsort(times[known], kind="stable")
    present, first = np.unique(times[known][order] // _HOUR, return_index=True)
    by_hour = np.split(speeds[known][order], first[1:])
    return (present + 0.5) * _HOUR, np.array([np.median(its) for _, its in zip(present, by_hour)])


def fetch_backup(body: str, start: float, stop: float) -> Optional[Samples]:
    velocity = _from_cdaweb(BACKUPS[body].velocity, start, stop)
    if velocity is None:
        return None
    times, vectors = velocity
    speeds = np.linalg.norm(vectors, axis=1)
    return _hourly(times, np.where(speeds < _FASTEST, speeds, np.nan))


def _looked_at(result: SearchResult, event: Event) -> dict[str, tuple[str, Interval]]:
    """What the attributes about each spacecraft start with, its name, and when to look at it."""
    prefixes = {p: partner_prefix(result.search, p) for p in event.partners}
    return {"reference": (result.search.reference, (event.start.timestamp(), event.stop.timestamp()))} | {
        f"{prefix}partner": (p, partner_interval(event, prefix)) for p, prefix in prefixes.items()}


def _measured(samples: Optional[Samples], interval: Interval) -> dict[str, Any]:
    if samples is None:
        return {"measured_fraction": 0.0}
    times, speeds = samples
    start, stop = interval
    inside = speeds[(times > start - _HOUR / 2) & (times < stop + _HOUR / 2)]  # each sample stands for one hour
    known = inside[np.isfinite(inside)]
    if len(known) == 0:
        return {"measured_fraction": 0.0}
    hours = max(len(inside), (stop - start) / _HOUR)  # the archive may end during the event
    return {"measured_wind_speed": float(np.median(known)), "measured_fraction": len(known) / hours}


def _stop_if(cancel: Cancel) -> None:
    if cancel():
        raise Cancelled("the search was cancelled")


def _download(intervals: Mapping[str, list[Interval]], fetch: Callable[[str, float, float], Any], cancel: Cancel,
              what: str = "solar wind speed") -> tuple[dict[str, Any], list[str]]:
    """What `fetch` gives for each body over all its intervals, and what could not be had."""
    samples, warnings, problems = {}, [], {}
    for body, its in intervals.items():
        if body not in SPEED_PRODUCTS:
            warnings.append(f"{body}: no hourly solar wind measurement is known for it")
            continue
        _stop_if(cancel)
        try:
            samples[body] = fetch(body, min(a for a, _ in its) - _HOUR, max(b for _, b in its) + _HOUR)
        except Exception as e:
            problems.setdefault(why(e), []).append(body)
    return samples, warnings + [f"Could not get the {what} measured at {', '.join(bodies)}: {problem}"
                                for problem, bodies in problems.items()]


def _in_pieces(fetch: FetchSpeed, body: str, start: float, stop: float, cancel: Cancel) -> Optional[Samples]:
    found = []
    for piece in np.arange(start - start % _HOUR, stop, _PIECE):  # from a full hour, so that no hour is cut in two
        _stop_if(cancel)
        end = min(piece + _PIECE, stop)
        samples = fetch(body, float(piece), float(end))
        if samples is not None:
            found.append([a[samples[0] < end] for a in samples])
    return tuple(map(np.concatenate, zip(*found))) if found else None


def _with_backup(body: str, measured: dict[str, Any], interval: Interval, fetch: FetchSpeed, cancel: Cancel,
                 warnings: list[str]) -> dict[str, Any]:
    """What was measured, or else what the backup instrument measured. Only around the event: it has a point every few seconds."""
    if measured.get("measured_fraction") or body not in BACKUPS:
        return measured
    instrument, (start, stop) = BACKUPS[body].name, interval
    try:
        found = _measured(_in_pieces(fetch, body, start - _HOUR, stop + _HOUR, cancel), interval)
    except Cancelled:
        raise
    except Exception as e:
        if measured or why(e) != _SILENT:  # or else it is said already, for the hourly data
            warnings.append(f"{body}: could not get the wind measured by {instrument}: {why(e)}")
        return measured
    return found | {"measured_wind_instrument": instrument} if found["measured_fraction"] else measured


def _event_times(event: Event) -> np.ndarray:
    start, stop = event.start.timestamp(), event.stop.timestamp()
    return np.linspace(start, stop, max(2, int((stop - start) / STEP) + 1))


def _measured_at(search: Search, event: Event) -> list[str]:
    starts = {search.reference: "reference"} | {p: f"{partner_prefix(search, p)}partner" for p in event.partners}
    return [body for body, start in starts.items() if f"{start}_measured_wind_speed" in event.attributes]


def measured_speeds(attributes: Mapping[str, Any], prefix: str) -> Optional[tuple[float, float]]:
    """At the reference and at the partner; one stands for the other where it is not measured."""
    known = [attributes.get(f"{start}_measured_wind_speed") for start in ("reference", f"{prefix}partner")]
    if known == [None, None]:
        return None
    return known[0] or known[1], known[1] or known[0]


def _confirmed(search: Search, event: Event, conditions: Mapping[str, Condition], orbits: Orbits) -> Event:
    """The event, with the number each condition gives for the measured speeds, and whether it is within the limit."""
    keys = attribute_keys(search, conditions)
    found: dict[str, Any] = {"wind_measured_at": ", ".join(_measured_at(search, event))}
    for partner in event.partners:
        prefix = partner_prefix(search, partner)
        speeds = measured_speeds(event.attributes, prefix)
        for use in search.conditions if speeds else ():
            condition, limit = conditions[use.id], use.limit or conditions[use.id].default_limit
            if condition.with_wind is None:
                continue
            wanted = {"params": condition.params.model_validate(use.params)} if "params" in signature(condition.with_wind).parameters else {}
            numbers = condition.with_wind(orbits(search.reference), orbits(partner), _event_times(event), *speeds, **wanted)
            if np.isfinite(numbers).any():
                best = numbers[limit.best(numbers)]
                found |= {f"{prefix}{keys[use.id]}_with_measured_wind": float(best),
                          f"{prefix}{keys[use.id]}_measured_wind_agrees": bool(limit.margin(best) >= 0)}
    return replace(event, attributes=event.attributes | found)


def _all_confirmed(search: Search, events: list[Event], conditions: Mapping[str, Condition], orbits: Orbits,
                   cancel: Cancel) -> tuple[list[Event], list[str]]:
    """An event that cannot be confirmed is kept as it is, for instance when the wind is slower than the spacecraft."""
    done: list[Event] = []
    problems: dict[str, list[Event]] = {}
    for event in events:
        _stop_if(cancel)
        try:
            done.append(_confirmed(search, event, conditions, orbits))
        except Cancelled:
            raise
        except Exception as e:
            done.append(event)
            problems.setdefault(str(e), []).append(event)
    return done, [f"{len(its)} event{'s' if len(its) > 1 else ''} from {its[0].start:%Y-%m-%d} could not be checked with "
                  f"the measured wind: {problem}" for problem, its in problems.items()]


def with_measured_wind(result: SearchResult, fetch: FetchSpeed = fetch_speed,
                       conditions: Optional[Mapping[str, Condition]] = None,
                       orbits: Optional[Orbits] = None, cancel: Cancel = lambda: False,
                       fetch_backup: FetchSpeed = fetch_backup) -> SearchResult:
    """The same result, whose events also have the median speed measured at each spacecraft and the fraction measured.

    With `conditions` and `orbits`, also what the conditions that depend on the wind give for these speeds."""
    looked_at = [_looked_at(result, event) for event in result.events]
    intervals: dict[str, list[Interval]] = {}
    for spacecraft in looked_at:
        for body, interval in spacecraft.values():
            intervals.setdefault(body, []).append(interval)
    fetch_backup = lru_cache(maxsize=None)(fetch_backup)  # the reference is the same for all its partners
    samples, warnings = _download(intervals, fetch, cancel)
    events = [
        replace(event, attributes=event.attributes | {
            f"{prefix}_{name}": value for prefix, (body, interval) in spacecraft.items()
            for name, value in _with_backup(body, _measured(samples[body], interval) if body in samples else {}, interval,
                                            fetch_backup, cancel, warnings).items()})
        for event, spacecraft in zip(result.events, looked_at)]
    if conditions is not None and orbits is not None:
        events, problems = _all_confirmed(result.search, events, conditions, orbits, cancel)
        warnings += problems
    return replace(result, events=tuple(events), warnings=(*result.warnings, *dict.fromkeys(warnings)))
