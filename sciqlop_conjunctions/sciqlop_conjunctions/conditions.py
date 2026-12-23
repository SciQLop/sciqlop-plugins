"""The built-in conditions. Each gives one number against time for a reference and a partner."""
from __future__ import annotations

from typing import Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .model import Condition, Evaluation, InvalidSearch, Limit, NoParams, OrbitLike
from .orbits import AU_KM

FRAME = "HCI"  # inertial, so positions at different times compare, and z is the Sun's rotation axis
_SOLAR_ROTATION = 2 * np.pi / (25.38 * 86400)  # rad/s, sidereal
_DELAY_TOLERANCE = 1.0  # s
_MAX_ITERATIONS = 50


class WindParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    wind_speed: float = Field(400.0, gt=0, title="Solar wind speed", json_schema_extra={"unit": "km/s"})
    wind_speed_max: Optional[float] = Field(None, gt=0, title="Wind speed up to", json_schema_extra={"unit": "km/s"},
                                            description="When the speed is not known: an event is found if any speed between the two works")

    @model_validator(mode="after")
    def _is_in_order(self):
        if self.wind_speed_max is not None and self.wind_speed_max <= self.wind_speed:
            raise ValueError(f"the second wind speed ({self.wind_speed_max:g}) must be above the first ({self.wind_speed:g})")
        return self

    def variants(self, count: int) -> list[WindParams]:
        """Evenly spread in travel time, because that is what the angle follows."""
        if self.wind_speed_max is None:
            return [self]
        slowness = np.linspace(1 / self.wind_speed, 1 / self.wind_speed_max, count)
        return [WindParams(wind_speed=float(1 / s)) for s in slowness]


def _norm(positions: np.ndarray) -> np.ndarray:
    return np.linalg.norm(positions, axis=-1)


def _refuse_the_sun(*positions: np.ndarray) -> None:
    if any(np.any(_norm(p) < 1) for p in positions):
        raise InvalidSearch("the Sun has no direction seen from itself: it can only be used with a distance")


def _angle(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """In degrees. Unlike arccos, accurate for small angles too."""
    _refuse_the_sun(p, q)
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
    raise InvalidSearch(f"the wind speed is too low: at {speed:g} km/s the wind is not faster than the spacecraft")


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


def same_plasma_with_wind(reference: OrbitLike, partner: OrbitLike, times: np.ndarray,
                          reference_speed: float, partner_speed: float) -> np.ndarray:
    """With the mean speed, as the wind changes on its way."""
    mean = WindParams(wind_speed=(reference_speed + partner_speed) / 2)
    return same_plasma(reference, partner, times, mean).value


def parker_connection_with_wind(reference: OrbitLike, partner: OrbitLike, times: np.ndarray,
                                reference_speed: float, partner_speed: float) -> np.ndarray:
    return _angle(_sun_footpoint(reference(times, FRAME), reference_speed),
                  _sun_footpoint(partner(times, FRAME), partner_speed))


def distance(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    return Evaluation(_norm(reference(times, FRAME) - partner(times, FRAME)) / AU_KM)


def _longitude(positions: np.ndarray) -> np.ndarray:
    _refuse_the_sun(positions)
    return np.degrees(np.arctan2(positions[:, 1], positions[:, 0]))


def _latitude(positions: np.ndarray) -> np.ndarray:
    _refuse_the_sun(positions)
    return np.degrees(np.arctan2(positions[:, 2], np.hypot(positions[:, 0], positions[:, 1])))


def longitude_difference(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    apart = np.abs(_longitude(reference(times, FRAME)) - _longitude(partner(times, FRAME)))
    return Evaluation(np.minimum(apart, 360 - apart))


def latitude_difference(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    return Evaluation(np.abs(_latitude(reference(times, FRAME)) - _latitude(partner(times, FRAME))))


def reference_sun_distance(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    return Evaluation(_norm(reference(times, FRAME)) / AU_KM)


def partner_sun_distance(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: NoParams) -> Evaluation:
    return Evaluation(_norm(partner(times, FRAME)) / AU_KM)


RADIAL_ALIGNMENT = Condition(
    id="sciqlop_conjunctions.radial_alignment", label="Radially aligned",
    description="Both spacecraft are in the same direction seen from the Sun, latitude included. Published lists often "
                "compare longitudes only: use Similar longitude for that, or about 10 degrees here. "
                "At least 175 degrees puts them on opposite sides.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=radial_alignment)

SAME_PLASMA = Condition(
    id="sciqlop_conjunctions.same_plasma", label="Sees the same plasma",
    description="The solar wind that passes one spacecraft also passes the other, earlier or later. "
                "The wind is assumed radial, and its speed the same all the way. "
                "With two speeds, an event is found if any speed between them works.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=same_plasma, params=WindParams,
    variants=WindParams.variants, with_wind=same_plasma_with_wind, largest=180)

PARKER_CONNECTION = Condition(
    id="sciqlop_conjunctions.parker_connection", label="Magnetically connected",
    description="Both spacecraft are on the same Parker spiral. An estimate from geometry: it ignores the magnetic "
                "polarity and the real structure of the wind. "
                "With two speeds, an event is found if any speed between them works.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=parker_connection, params=WindParams,
    variants=WindParams.variants, with_wind=parker_connection_with_wind, largest=180)

DISTANCE = Condition(
    id="sciqlop_conjunctions.distance", label="Distance",
    description="How far apart the spacecraft are. Not meant for separations below about 1000 km.",
    quantity="Distance", unit="AU", default_limit=Limit(max=0.1), evaluate=distance)

LONGITUDE_DIFFERENCE = Condition(
    id="sciqlop_conjunctions.longitude_difference", label="Similar longitude",
    description="Both spacecraft are at about the same solar longitude, whatever their latitudes.",
    quantity="Longitude difference", unit="deg", default_limit=Limit(max=5), evaluate=longitude_difference)

LATITUDE_DIFFERENCE = Condition(
    id="sciqlop_conjunctions.latitude_difference", label="Similar latitude",
    description="Both spacecraft are at about the same latitude above the Sun's equator.",
    quantity="Latitude difference", unit="deg", default_limit=Limit(max=5), evaluate=latitude_difference)

REFERENCE_SUN_DISTANCE = Condition(
    id="sciqlop_conjunctions.reference_sun_distance", label="Reference's distance to the Sun",
    description="How far from the Sun the reference is.",
    quantity="Distance to the Sun", unit="AU", default_limit=Limit(max=1), evaluate=reference_sun_distance)

PARTNER_SUN_DISTANCE = Condition(
    id="sciqlop_conjunctions.partner_sun_distance", label="Partner's distance to the Sun",
    description="How far from the Sun the partner is.",
    quantity="Distance to the Sun", unit="AU", default_limit=Limit(max=0.5), evaluate=partner_sun_distance)

BUILTIN = (RADIAL_ALIGNMENT, SAME_PLASMA, PARKER_CONNECTION, DISTANCE, LONGITUDE_DIFFERENCE, LATITUDE_DIFFERENCE,
           REFERENCE_SUN_DISTANCE, PARTNER_SUN_DISTANCE)
