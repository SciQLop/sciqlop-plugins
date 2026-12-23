"""Adds to each event the solar wind speed that was really measured, and how much of the event was measured."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional

import numpy as np

from .engine import partner_prefix
from .model import Event, SearchResult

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

_HOUR = 3600.0

Samples = tuple[np.ndarray, np.ndarray]
FetchSpeed = Callable[[str, float, float], Optional[Samples]]
"""(body, start, stop) -> epoch seconds and km/s, NaN where not measured, or None when there is nothing."""
Interval = tuple[float, float]


def fetch_speed(body: str, start: float, stop: float) -> Optional[Samples]:
    import speasy
    speed = speasy.get_data(f"cda/{SPEED_PRODUCTS[body]}", *(datetime.fromtimestamp(t, tz=timezone.utc) for t in (start, stop)))
    if speed is None:
        return None
    values = np.asarray(speed.values, dtype=np.float64).reshape(len(speed.time), -1)[:, 0]
    return speed.time.astype("datetime64[ns]").astype("int64") / 1e9, np.where(values > 0, values, np.nan)


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def _partner_interval(event: Event, prefix: str) -> Interval:
    """When the event is seen at the partner: later or earlier than at the reference if the condition has a delay."""
    names = [n for n in event.attributes if n.startswith(prefix) and n.endswith("partner_start")]
    if not names:
        return event.start.timestamp(), event.stop.timestamp()
    return _epoch(event.attributes[names[0]]), _epoch(event.attributes[names[0].removesuffix("start") + "stop"])


def _looked_at(result: SearchResult, event: Event) -> dict[str, tuple[str, Interval]]:
    """What the attributes about each spacecraft start with, its name, and when to look at it."""
    prefixes = {p: partner_prefix(result.search, p) for p in event.partners}
    return {"reference": (result.search.reference, (event.start.timestamp(), event.stop.timestamp()))} | {
        f"{prefix}partner": (p, _partner_interval(event, prefix)) for p, prefix in prefixes.items()}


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


def _download(intervals: Mapping[str, list[Interval]], fetch: FetchSpeed) -> tuple[dict[str, Optional[Samples]], list[str]]:
    samples, warnings = {}, []
    for body, its in intervals.items():
        if body not in SPEED_PRODUCTS:
            warnings.append(f"{body}: no hourly solar wind measurement is known for it")
            continue
        try:
            samples[body] = fetch(body, min(a for a, _ in its) - _HOUR, max(b for _, b in its) + _HOUR)
        except Exception as e:
            warnings.append(f"{body}: could not get the measured solar wind speed: {e}")
    return samples, warnings


def with_measured_wind(result: SearchResult, fetch: FetchSpeed = fetch_speed) -> SearchResult:
    """The same result, whose events also have the median speed measured at each spacecraft and the fraction measured."""
    looked_at = [_looked_at(result, event) for event in result.events]
    intervals: dict[str, list[Interval]] = {}
    for spacecraft in looked_at:
        for body, interval in spacecraft.values():
            intervals.setdefault(body, []).append(interval)
    samples, warnings = _download(intervals, fetch)
    events = tuple(
        replace(event, attributes=event.attributes | {
            f"{prefix}_{name}": value for prefix, (body, interval) in spacecraft.items() if body in samples
            for name, value in _measured(samples[body], interval).items()})
        for event, spacecraft in zip(result.events, looked_at))
    return replace(result, events=events, warnings=(*result.warnings, *warnings))
