"""Whether two winds that seem to come from the same place on the Sun look alike where they were measured.

Three of the criteria of Dakeyo et al. 2026, https://doi.org/10.3847/1538-4357/ae80a4, hour by hour, without the CMEs.
Nothing is removed: each event says how many hours pass."""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache, partial
from typing import Any, Callable, Mapping, Optional

import numpy as np

from .cme import Cme, in_a_cme, usual_cmes
from .conditions import FRAME, norm
from .engine import Orbits, attribute_keys, partner_prefix
from .measurements import (_FASTEST, _HOUR, Cancel, FetchSpeed, Samples, _download, _hourly, _in_pieces, _stop_if, fetch_field, why)
from .model import Cancelled, Condition, ConditionUse, Event, OrbitLike, SearchResult
from .orbits import AU_KM
from .quicklook import PRODUCTS
from .same_source import SAME_SOURCE

CmesOf = Callable[[str], Optional[list[Cme]]]
"""The CMEs a spacecraft saw, or None when nobody listed them."""

_MASS_FLUX = (0.5, 2.0)  # ratio
_GAIN = (-128.0, 256.0)  # km/s each time the distance is multiplied by ten
_FAR_ENOUGH = 2.0  # ratio of the distances: closer, a small difference of speed would be a huge gain
_SPEEDS_TRIED = 9
_SPAN_I = "PSP_SWP_SPI_SF00_L3_MOM"
_SPAN_I_REACH = {"V": 0.25, "N": 0.15}
"""au. Further, SPAN-i misses a part of the wind: over 14 passages, its density is 1.1 to 0.9 times the one of the plasma noise
below 0.15 au, and 0.6 beyond."""


@dataclass(frozen=True)
class _Seen:
    """What a spacecraft measured at some times, NaN where it did not."""
    distance: np.ndarray  # au
    field: np.ndarray  # nT, away from the Sun
    speed: np.ndarray
    density: np.ndarray
    in_cme: Optional[np.ndarray]


def _hours(event: Event) -> np.ndarray:
    """The middle of each hour of the event, or of the event when it is shorter."""
    start, stop = event.start.timestamp(), event.stop.timestamp()
    count = max(1, round((stop - start) / _HOUR))
    return start + (np.arange(count) + 0.5) * (stop - start) / count


def _pairs(use: ConditionUse, condition: Condition, reference: OrbitLike, partner: OrbitLike, hours: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The hours when the condition holds, for the speed that suits each best, and when the partner sees the same source."""
    params = condition.params.model_validate(use.params)
    tried = [condition.evaluate(reference, partner, hours, p) for p in condition.variants(params, _SPEEDS_TRIED)]
    angles = np.array([np.where(np.isnan(e.value), np.inf, e.value) for e in tried])
    best = angles.argmin(axis=0), np.arange(len(hours))
    holds = (use.limit or condition.default_limit).margin(angles[best]) >= 0
    return hours[holds], np.array([e.partner_times for e in tried])[best][holds]


def _hourly_wind(fetch: FetchSpeed, body: str, start: float, stop: float) -> dict[str, Optional[Samples]]:
    return {quantity: fetch(sources[-1].products[0], start, stop) for quantity, sources in PRODUCTS[body].items()}


def _at(samples: Optional[Samples], times: np.ndarray) -> np.ndarray:
    """The nearest sample of each time, NaN when there is none within half an hour."""
    if samples is None or len(samples[0]) == 0:
        return np.full(len(times), np.nan)
    known, values = samples
    nearest = np.rint(np.interp(times, known, np.arange(len(known)))).astype(int)
    return np.where(np.abs(known[nearest] - times) <= _HOUR / 2 + 1, values.reshape(len(known), -1)[nearest, 0], np.nan)


def _from_span_i(variable: str, times: np.ndarray, fetch: FetchSpeed, cancel: Cancel) -> np.ndarray:
    found = _in_pieces(fetch, f"{_SPAN_I}/{variable}", times.min() - _HOUR, times.max() + _HOUR, cancel)
    if found is None:
        return np.full(len(times), np.nan)
    size = np.linalg.norm(found[1], axis=1)
    return _at(_hourly(found[0], np.where((size > 0) & (size < _FASTEST), size, np.nan)), times)


def _completed(wind: dict[str, np.ndarray], times: np.ndarray, distance: np.ndarray, fetch: FetchSpeed, cancel: Cancel,
               warnings: list[str]) -> dict[str, np.ndarray]:
    """Parker often has no hourly data close to the Sun, where SPAN-i works best."""
    done = dict(wind)
    for quantity, variable in (("V", "VEL_RTN_SUN"), ("N", "DENS")):
        missing = np.isnan(wind[quantity]) & (distance <= _SPAN_I_REACH[quantity])
        try:
            done[quantity][missing] = _from_span_i(variable, times[missing], fetch, cancel) if missing.any() else np.nan
        except Cancelled:
            raise
        except Exception as e:
            warnings.append(f"Could not get the wind measured by SPAN-i: {why(e)}")
    return done


def _seen(body: str, orbit: OrbitLike, times: np.ndarray, hourly_wind: Optional[Mapping[str, Optional[Samples]]], fetch: FetchSpeed,
          cmes: Optional[list[Cme]], cancel: Cancel, warnings: list[str]) -> _Seen:
    distance = norm(orbit(times, FRAME)) / AU_KM
    wind = {quantity: _at((hourly_wind or {}).get(quantity), times) for quantity in "BVN"}
    if body == "Parker Solar Probe":
        wind = _completed(wind, times, distance, fetch, cancel, warnings)
    return _Seen(distance, wind["B"], wind["V"], wind["N"], in_a_cme(cmes, times))


def _within(values: np.ndarray, limits: tuple[float, float]) -> np.ndarray:
    """1 or 0, NaN when it is not known."""
    return np.where(np.isnan(values), np.nan, (values > limits[0]) & (values < limits[1]))


def _median(name: str, values: np.ndarray) -> dict[str, float]:
    return {name: float(np.nanmedian(values))} if np.isfinite(values).any() else {}


def _compared(here: _Seen, there: _Seen) -> dict[str, Any]:
    """An hour passes when everything is known and fits. It fails as soon as something does not, or during a CME."""
    polarity = np.where(np.isnan(here.field * there.field), np.nan, np.sign(here.field) == np.sign(there.field))
    flux = here.density * here.speed * here.distance ** 2 / (there.density * there.speed * there.distance ** 2)
    decades = np.log10(there.distance / here.distance)
    apart = np.abs(decades) >= np.log10(_FAR_ENOUGH)
    gain = np.where(apart, (there.speed - here.speed) / np.where(apart, decades, 1), np.nan)
    checks = np.array([polarity, _within(flux, _MASS_FLUX), np.where(apart, _within(gain, _GAIN), 1.0)])
    listed = [seen.in_cme for seen in (here, there) if seen.in_cme is not None]
    in_cme = np.any(listed, axis=0) if listed else np.zeros(len(polarity), bool)
    failed = (checks == 0).any(axis=0) | in_cme
    return {"hours_passed": int(((checks == 1).all(axis=0) & ~in_cme).sum()), "hours_failed": int(failed.sum()),
            **({"same_polarity_fraction": float(np.nanmean(polarity))} if np.isfinite(polarity).any() else {}),
            **_median("mass_flux_ratio", flux), **_median("speed_gain_km_s", gain),
            **({"cme_fraction": float(in_cme.mean())} if listed else {})}


_NOTHING = {"hours_passed": 0, "hours_failed": 0}


def with_checks(result: SearchResult, conditions: Mapping[str, Condition], orbits: Orbits, fetch: FetchSpeed = fetch_field,
                cmes_of: CmesOf = usual_cmes, cancel: Cancel = lambda: False) -> SearchResult:
    """The same result, whose events also say how many hours the two winds look alike, if it is what was searched."""
    search = result.search
    use = next((u for u in search.conditions if u.id == SAME_SOURCE.id), None)
    if use is None or not result.events:
        return result
    condition, key = conditions[use.id], attribute_keys(search, conditions)[use.id]
    _stop_if(cancel)
    cmes_of = lru_cache(maxsize=None)(cmes_of)
    looked_at = {(i, p): _pairs(use, condition, orbits(search.reference), orbits(p), _hours(event))
                 for i, event in enumerate(result.events) for p in event.partners}
    intervals: dict[str, list[tuple[float, float]]] = {}
    for (_, partner), pair in looked_at.items():
        for body, times in zip((search.reference, partner), pair):
            intervals.setdefault(body, []).extend([(times.min(), times.max())] if len(times) else [])
    winds, warnings = _download({body: its for body, its in intervals.items() if its}, partial(_hourly_wind, fetch), cancel, "solar wind")

    def checked(i: int, partner: str) -> dict[str, Any]:
        _stop_if(cancel)
        times = looked_at[i, partner]
        seen = [_seen(body, orbits(body), its, winds.get(body), fetch, cmes_of(body), cancel, warnings)
                for body, its in zip((search.reference, partner), times) if len(its)]
        return _compared(*seen) if seen else _NOTHING
    events = [replace(event, attributes=event.attributes | {f"{partner_prefix(search, p)}{key}_{name}": value for p in event.partners
                                                            for name, value in checked(i, p).items()})
              for i, event in enumerate(result.events)]
    return replace(result, events=tuple(events), warnings=(*result.warnings, *dict.fromkeys(warnings)))
