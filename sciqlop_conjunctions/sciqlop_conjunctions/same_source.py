"""Two spacecraft in winds that left the same place on the Sun, a few days apart at most, after Dakeyo et al. 2026:
https://doi.org/10.3847/1538-4357/ae80a4. From the orbits and a constant wind speed only: no model of the corona."""
from __future__ import annotations

import numpy as np
from pydantic import Field

from .conditions import FRAME, SOLAR_ROTATION, WindParams, _arrival_times, _rotate_z, angle, norm
from .model import Condition, Evaluation, Limit, OrbitLike
from .orbits import STEP

_DAY = 86400.0
_COARSE = 6  # steps: the Sun turns by half a degree in an hour


class SourceParams(WindParams):
    days: float = Field(2.0, ge=0, le=10, title="Left the Sun within", json_schema_extra={"unit": "days"},
                        description="How long after or before the other wind. The Sun turns by 14 degrees a day")

    def variants(self, count: int) -> list[SourceParams]:
        return [self.model_copy(update={"wind_speed": v.wind_speed, "wind_speed_max": None}) for v in super().variants(count)]


def _feet(positions: np.ndarray, departures: np.ndarray, since: float) -> np.ndarray:
    """In a frame that turns with the Sun. Only the direction counts: the wind goes straight out, so it left from below the spacecraft."""
    return _rotate_z(positions, -SOLAR_ROTATION * (departures - since))


def _nearest(feet: np.ndarray, others: np.ndarray, middle: np.ndarray, reach: int) -> np.ndarray:
    """For each foot, the index of the closest of `others`, at most `reach` from `middle`. Every hour first, then around the best:
    an iteration would not converge for a spacecraft that turns as fast as the Sun, as Parker does at perihelion."""
    best, closest = middle.copy(), np.full(len(feet), -np.inf)
    towards = others / np.maximum(norm(others), 1)[:, None]

    def look(at: np.ndarray) -> None:
        near = np.einsum("ij,ij->i", feet, towards[at])
        better = near > closest  # never where it is unknown
        best[better], closest[better] = at[better], near[better]
    for offset in {0, reach, -reach, *range(-reach, reach, _COARSE)}:
        look(middle + offset)
    around = best.copy()
    for offset in range(1 - _COARSE, _COARSE):
        look(np.clip(around + offset, middle - reach, middle + reach))
    return best


def _evaluate(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, days: float, here: float, there: float) -> Evaluation:
    """With the speed of the wind at each spacecraft."""
    value, seen = np.full(len(times), np.nan), np.full(len(times), np.nan)
    positions = reference(times, FRAME)
    left = times - norm(positions) / here
    known = np.isfinite(left)
    if not known.any():
        return Evaluation(value, partner_times=seen)
    left, since, reach = left[known], left[known].min(), int(round(days * _DAY / STEP))
    departures = since + STEP * np.arange(-reach, int((left.max() - since) / STEP) + reach + 2)
    arrivals = _arrival_times(np.zeros_like(departures), partner, departures, there)
    feet, others = _feet(positions[known], left, since), _feet(partner(arrivals, FRAME), departures, since)
    best = _nearest(feet, others, np.rint((left - since) / STEP).astype(int) + reach, reach)
    value[known], seen[known] = angle(feet, others[best]), arrivals[best]
    return Evaluation(value, partner_times=np.where(np.isnan(value), np.nan, seen))


def same_source(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: SourceParams) -> Evaluation:
    return _evaluate(reference, partner, times, params.days, params.wind_speed, params.wind_speed)


def same_source_with_wind(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, reference_speed: float, partner_speed: float,
                          params: SourceParams) -> np.ndarray:
    return _evaluate(reference, partner, times, params.days, reference_speed, partner_speed).value


SAME_SOURCE = Condition(
    id="sciqlop_conjunctions.same_source", label="Wind from the same source",
    description="Each spacecraft sees wind that left the same place on the Sun, at most 2 days apart. It is not the same plasma. "
                "A geometric estimate, after Dakeyo et al. 2026: it gives the right days, but not the exact hours, because the corona "
                "is not modelled. The wind is assumed radial, at a constant speed. With two speeds, any speed between them counts.",
    quantity="Angle", unit="deg", default_limit=Limit(max=5), evaluate=same_source, params=SourceParams,
    variants=SourceParams.variants, with_wind=same_source_with_wind, largest=180)
