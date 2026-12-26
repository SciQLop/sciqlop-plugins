"""Where the spacecraft of an event are: how far from the Sun, and what a map of them needs. No Qt here."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Mapping

import numpy as np

from .conditions import FRAME, SOLAR_ROTATION
from .engine import Orbits, partner_prefix
from .measurements import measured_speeds
from .model import Event, OrbitError, Search, SearchResult, seen_as_same_source
from .orbits import AU_KM

_DAY = 86400.0
_J2000 = 946728000.0
_USUAL_SPEED = 400.0
MOST_WOUND = 20.0  # au: beyond, the field lines turn too many times to be followed
_SUN_NODE, _SUN_TILT = 75.76, np.radians(7.25)  # of the Sun's equator on the ecliptic of J2000
_PRECESSION = 3.82e-5  # degrees a day


@dataclass(frozen=True)
class Place:
    body: str
    when: float
    longitude: float  # degrees, in a frame that does not turn with the Sun
    latitude: float
    distance: float  # au


@dataclass(frozen=True)
class Wind:
    speeds: Mapping[str, float]  # km/s, by spacecraft
    source: str


def best_time(event: Event) -> float:
    """When the first condition holds best with the first partner. Unlike the middle, it is never in a gap nor between two joined events."""
    times = (value for name, value in event.attributes.items() if name.endswith("_closest_time"))
    return datetime.fromisoformat(next(times, event.start.isoformat())).timestamp()


def _looked_at(search: Search, event: Event) -> dict[str, tuple[str, float]]:
    """What the attributes about each spacecraft start with, its name, and when it is at the best time."""
    seen = {"reference": (search.reference, best_time(event))}
    for partner in event.partners:
        start = f"{partner_prefix(search, partner)}partner"
        seen[start] = partner, datetime.fromisoformat(event.attributes[f"{start}_at_best"]).timestamp()
    return seen


def _attributes(start: str, position: np.ndarray) -> dict[str, float]:
    x, y, z = map(float, position)
    distance = float(np.linalg.norm(position))
    return {f"{start}_distance_au": distance / AU_KM, f"{start}_longitude_deg": float(np.degrees(np.arctan2(y, x)) % 360),
            f"{start}_latitude_deg": float(np.degrees(np.arctan2(z, np.hypot(x, y))))}


def _positions(times: Mapping[str, list[float]], orbits: Orbits) -> dict[tuple[str, float], np.ndarray]:
    """Those that are known, by body and time."""
    found = {}
    for body, its_times in times.items():
        try:
            positions = orbits(body)(np.array(its_times), FRAME)
        except OrbitError:
            continue
        found |= {(body, t): p for t, p in zip(its_times, positions) if np.isfinite(p).all() and (p.any() or body == "Sun")}
    return found


def with_places(result: SearchResult, orbits: Orbits) -> SearchResult:
    """The same result, whose events also say where each spacecraft is at the best time."""
    looked_at = [_looked_at(result.search, event) for event in result.events]
    times = defaultdict(list)
    for spacecraft in looked_at:
        for body, when in spacecraft.values():
            times[body].append(when)
    positions = _positions(times, orbits)
    found: list[dict[str, Any]] = [
        {name: value for start, seen in spacecraft.items() if seen in positions
         for name, value in _attributes(start, positions[seen]).items()} for spacecraft in looked_at]
    return replace(result, events=tuple(replace(e, attributes=e.attributes | f) for e, f in zip(result.events, found)))


def placed(search: Search, event: Event) -> dict[str, Place]:
    """By what the attributes about each spacecraft start with. Nothing without the reference: the others are compared to it."""
    a = event.attributes
    if "reference_distance_au" not in a:
        return {}
    return {start: Place(body, when, a[f"{start}_longitude_deg"], a[f"{start}_latitude_deg"], a[f"{start}_distance_au"])
            for start, (body, when) in _looked_at(search, event).items() if f"{start}_distance_au" in a}


def places(search: Search, event: Event) -> list[Place]:
    """The reference, then the partners that are known."""
    return list(placed(search, event).values())


def earth(when: float) -> Place:
    """Good to about 0.01 degree: https://aa.usno.navy.mil/faq/sun_approx"""
    days = (when - _J2000) / _DAY
    anomaly = np.radians(357.529 + 0.98560028 * days)
    sun = 280.459 + 0.98564736 * days + 1.915 * np.sin(anomaly) + 0.020 * np.sin(2 * anomaly)
    from_node = np.radians(sun + 180 - _PRECESSION * days - _SUN_NODE)
    longitude = np.degrees(np.arctan2(np.cos(_SUN_TILT) * np.sin(from_node), np.cos(from_node)))
    return Place("Earth", when, float(longitude % 360), float(np.degrees(np.arcsin(-np.sin(_SUN_TILT) * np.sin(from_node)))),
                 float(1.00014 - 0.01671 * np.cos(anomaly) - 0.00014 * np.cos(2 * anomaly)))


def spiral(place: Place, speed: float, reach: float) -> tuple[np.ndarray, np.ndarray]:
    """Longitudes (degrees) and distances (au) of the magnetic field line through a place, from the Sun to `reach`."""
    distances = np.linspace(0, reach, 1000)
    turned = np.degrees(SOLAR_ROTATION * (distances - place.distance) * AU_KM / speed)
    return place.longitude - turned, distances


def _searched_wind(event: Event) -> tuple[float, str]:
    def first(end: str) -> list[float]:
        return [v for name, v in event.attributes.items() if name.endswith(end) and "measured" not in name][:1]
    needed = first("_start_wind_speed") + first("_stop_wind_speed") or first("_wind_speed")
    return (float(np.mean(needed)), "searched") if needed else (_USUAL_SPEED, "usual speed")


def wind(search: Search, event: Event) -> Wind:
    """At each spacecraft: measured there or at the other one, as for the angles of the table, or else what was searched.
    Always what was searched for winds from the same source: it says when each spacecraft was looked at."""
    speed, source = _searched_wind(event)
    speeds = dict.fromkeys((*event.partners, search.reference), speed)
    for partner in () if seen_as_same_source(event) else event.partners:
        measured = measured_speeds(event.attributes, partner_prefix(search, partner))
        if measured:
            speeds |= {search.reference: measured[0], partner: measured[1]}
            source = "measured"
    return Wind(speeds, source)
