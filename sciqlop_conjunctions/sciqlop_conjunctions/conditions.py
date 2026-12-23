"""The built-in conditions. Each gives one number against time for a reference and a partner."""
from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .model import Condition, Evaluation, InvalidSearch, Limit, NoParams, OrbitLike
from .orbits import AU_KM

FRAME = "HCI"  # inertial, so positions at different times compare, and z is the Sun's rotation axis
_SOLAR_ROTATION = 2 * np.pi / (25.38 * 86400)  # rad/s, sidereal
_DELAY_TOLERANCE = 1.0  # s
_MAX_ITERATIONS = 50


class WindParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    wind_speed: float = Field(400.0, gt=0, title="Solar wind speed", json_schema_extra={"unit": "km/s"})


def _norm(positions: np.ndarray) -> np.ndarray:
    return np.linalg.norm(positions, axis=-1)


def _angle(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """In degrees. Unlike arccos, accurate for small angles too."""
    if np.any(_norm(p) < 1) or np.any(_norm(q) < 1):
        raise InvalidSearch("the Sun has no direction seen from itself: it can only be used with a distance")
    return np.degrees(np.arctan2(_norm(np.cross(p, q)), np.sum(p * q, axis=-1)))


def _rotate_z(positions: np.ndarray, angle: np.ndarray) -> np.ndarray:
    cos, sin = np.cos(angle), np.sin(angle)
    x, y, z = positions.T
    return np.stack([cos * x - sin * y, sin * x + cos * y, z], axis=-1)


def _filled(times: np.ndarray, distance: np.ndarray) -> np.ndarray:
    """Unknown distances guessed from their neighbours."""
    known = np.isfinite(distance)
    return np.interp(times, times[known], distance[known]) if known.any() else distance


def _arrival_times(distance: np.ndarray, partner: OrbitLike, times: np.ndarray, speed: float) -> np.ndarray:
    """When the wind at `distance` at `times` is at the partner's distance; before `times` if it is closer to the Sun.

    Fixed-point iteration: it converges because a spacecraft moves away from the Sun slower than the wind.
    A gap in the partner's orbit is guessed across, because an early iteration can fall in it when the arrival
    doesn't. An arrival inside the gap has no position, so it still ends up unknown."""
    delay = np.zeros_like(times)
    for _ in range(_MAX_ITERATIONS):
        asked = times + delay
        updated = (_filled(asked, _norm(partner(asked, FRAME))) - distance) / speed
        settled, delay = not np.any(np.abs(updated - delay) > _DELAY_TOLERANCE), updated
        if settled:
            return times + delay
    raise InvalidSearch(f"wind_speed is too low: at {speed:g} km/s the wind is not faster than the spacecraft")


def _sun_footpoint(positions: np.ndarray, speed: float) -> np.ndarray:
    """The position followed back to the Sun along its Parker spiral; only its direction is meaningful."""
    return _rotate_z(positions, _SOLAR_ROTATION * _norm(positions) / speed)


def radial_alignment(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    return Evaluation(_angle(reference(times, FRAME), partner(times, FRAME)))


def same_plasma(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: WindParams) -> Evaluation:
    here = reference(times, FRAME)
    arrival = _arrival_times(_norm(here), partner, times, params.wind_speed)
    return Evaluation(_angle(here, partner(arrival, FRAME)), partner_times=arrival)


def parker_connection(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: WindParams) -> Evaluation:
    return Evaluation(_angle(_sun_footpoint(reference(times, FRAME), params.wind_speed),
                             _sun_footpoint(partner(times, FRAME), params.wind_speed)))


def distance(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    return Evaluation(_norm(reference(times, FRAME) - partner(times, FRAME)) / AU_KM)


RADIAL_ALIGNMENT = Condition(
    id="sciqlop_conjunctions.radial_alignment", label="Radially aligned",
    description="Both spacecraft are in the same direction seen from the Sun.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=radial_alignment)

SAME_PLASMA = Condition(
    id="sciqlop_conjunctions.same_plasma", label="Sees the same plasma",
    description="The solar wind that passes one spacecraft also passes the other, earlier or later. "
                "The wind is assumed radial, at a constant speed.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=same_plasma, params=WindParams)

PARKER_CONNECTION = Condition(
    id="sciqlop_conjunctions.parker_connection", label="Magnetically connected",
    description="Both spacecraft are on the same Parker spiral. An estimate from geometry: it ignores the magnetic "
                "polarity and the real structure of the wind.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=parker_connection, params=WindParams)

DISTANCE = Condition(
    id="sciqlop_conjunctions.distance", label="Distance",
    description="How far apart the spacecraft are. Not meant for separations below about 1000 km.",
    quantity="Distance", unit="AU", default_limit=Limit(max=0.1), evaluate=distance)

BUILTIN = (RADIAL_ALIGNMENT, SAME_PLASMA, PARKER_CONNECTION, DISTANCE)
