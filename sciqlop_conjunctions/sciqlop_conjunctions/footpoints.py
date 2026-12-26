"""Where on the Sun the magnetic field lines of an event come from, to find their source on a synoptic map. No Qt here."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .model import Event, Search, SearchResult, seen_as_cme, seen_as_same_source
from .orbits import AU_KM
from .places import MOST_WOUND, Place, earth, placed, wind

_DAY = 86400.0
_J2000 = 946728000.0
_SAME_TIME = 60.0  # s
_TURN = 14.1844  # degrees a day
_NODE_AT_J2000 = 336.919
"""Carrington longitude of the x axis of HCI, from the rotation of the IAU: https://doi.org/10.1007/s10569-017-9805-5"""
_FIRST_ROTATION, _MEAN_ROTATION = -42447.273, 27.2752316
"""Days from 1970 to rotation 0, and its mean length as seen from the Earth: Meeus, Astronomical Algorithms, chapter 29."""


@dataclass(frozen=True)
class Foot:
    body: str
    longitude: float  # degrees, Carrington
    latitude: float
    rotation: int  # of Carrington, when the wind left the Sun
    speed: float  # km/s, of that wind


def _carrington(longitude: float, when: float) -> float:
    return (longitude + _NODE_AT_J2000 - _TURN * (when - _J2000) / _DAY) % 360


def _rotation(when: float) -> int:
    """It changes when the Earth is at longitude 0, up to some hours from the mean."""
    mean = (when / _DAY - _FIRST_ROTATION) / _MEAN_ROTATION
    return round(mean - (1 - _carrington(earth(when).longitude, when) / 360))


def foot(place: Place, speed: float) -> Foot:
    """The wind goes straight out, so it left from what was below the spacecraft at that time."""
    left = place.when - place.distance * AU_KM / speed
    return Foot(place.body, _carrington(place.longitude, left), place.latitude, _rotation(left), speed)


def _speeds(search: Search, event: Event, seen: list[Place]) -> dict[str, float]:
    """Of the wind the map is drawn with. But plasma that goes from the reference to a partner has the speed that takes it there.
    A CME does not: it is not the wind these field lines are drawn in. Nor do two winds from the same source: they are not the same plasma."""
    here, *others = seen[:1] if seen_as_cme(event) or seen_as_same_source(event) else seen
    carried = {there.body: (there.distance - here.distance) * AU_KM / (there.when - here.when)
               for there in others if abs(there.when - here.when) > _SAME_TIME
               and (there.distance > here.distance) == (there.when > here.when)}
    first = {here.body: speed for speed in list(carried.values())[:1]}
    return {**wind(search, event).speeds, **first, **carried}


def feet(search: Search, event: Event) -> dict[str, Foot]:
    """By what the attributes about each spacecraft start with."""
    seen = placed(search, event)
    speeds = _speeds(search, event, list(seen.values())) if seen else {}
    return {start: foot(place, speeds[place.body]) for start, place in seen.items() if 0 < place.distance <= MOST_WOUND}


def _with_feet(search: Search, event: Event) -> Event:
    found = {f"{start}_footpoint_carrington_{name}": value for start, its in feet(search, event).items()
             for name, value in (("longitude_deg", its.longitude), ("rotation", its.rotation))} | {
        f"{start}_footpoint_speed_km_s": its.speed for start, its in feet(search, event).items()}
    return replace(event, attributes=event.attributes | found)


def with_feet(result: SearchResult) -> SearchResult:
    """The same result, whose events also say where the field line of each spacecraft leaves the Sun."""
    return replace(result, events=tuple(_with_feet(result.search, event) for event in result.events))
