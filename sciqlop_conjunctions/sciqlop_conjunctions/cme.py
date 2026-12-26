"""The same CME seen by two spacecraft, from a list of the CMEs of each. Links made by hand come first."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import catalog
from .conditions import FRAME, angle, norm
from .model import BodyError, Condition, ConjunctionError, Evaluation, Limit, Listed, OrbitLike, from_epoch, seen_at
from .orbits import AU_KM

log = logging.getLogger(__name__)

BY_HAND, FITS = "by hand (LineupCAT)", "possible: arrival time fits"
_HOUR = 3600.0
_LISTS, _LINEUPS = "icmecat", "lineupcat"
_OTHER_NAMES = {"earth": "wind", "vex": "venus", "venusexpress": "venus", "psp": "parkersolarprobe", "solo": "solarorbiter", "so": "solarorbiter",
                "sta": "stereoa", "stb": "stereob"}
_SAME_CME = 12 * _HOUR  # two authors rarely see the same CME start at the same time, and two CMEs are rarely that close
_QUIET = 60 * 86400.0  # s: so long without a CME can happen in a list that goes on
_BEFORE, _AFTER = 24 * _HOUR, 15 * _HOUR  # the wind is disturbed there too
_LONGEST_WAY = 40 * 86400.0  # s: more than a CME takes between two spacecraft
_TOO_FAST = 3000.0  # km/s: seen almost at once by both, a CME is wide, it did not go from one to the other
_SHORT_WAY = 0.05  # au: closer, the spacecraft say nothing of the speed
NO_LIST = ("no list of its CMEs. Sign in to CoCat to get those of HELIO4CAST (right-click Catalogs (cocat-rs) in the Catalogs pane), "
           "or choose a catalog")
CREDIT = ("The lists are HELIO4CAST's ICMECAT and LineupCAT (Moestl, Weiler, Davies et al.), whose authors ask to be contacted "
          "before you publish results made with them.")


class SameCmeParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    slowest: float = Field(300.0, gt=0, title="Slowest CME", json_schema_extra={"unit": "km/s"})
    fastest: float = Field(1000.0, gt=0, title="Fastest CME", json_schema_extra={"unit": "km/s"})
    margin: float = Field(12.0, ge=0, title="Margin on the arrival", json_schema_extra={"unit": "h"},
                          description="A CME is wide and not round: it can arrive earlier or later than its speed says")
    by_hand_only: bool = Field(False, title="Only links made by hand",
                               description="Those of LineupCAT: Parker, Solar Orbiter, BepiColombo, Stereo-A and Wind, 2020 to 2024")
    catalogs: dict[str, str] = Field({}, title="Lists of CMEs", json_schema_extra={"widget": "catalogs"}, description=CREDIT)

    @model_validator(mode="after")
    def _is_in_order(self):
        if self.fastest <= self.slowest:
            raise ValueError(f"the fastest CME ({self.fastest:g} km/s) must be above the slowest ({self.slowest:g})")
        return self


@dataclass(frozen=True)
class Cme:
    start: float
    stop: float


@dataclass(frozen=True)
class Pair:
    """Indices in the lists of the reference and of the partner."""
    here: int
    there: int
    link: str
    candidates: int  # how many of the partner's CMEs arrive at a possible time


def _said(pair: Pair) -> str:
    unsure = pair.link == FITS and pair.candidates > 1
    return f"{pair.link}, {pair.candidates} candidates" if unsure else pair.link


class ListError(BodyError):
    def __init__(self, body: str, reason: str):
        super().__init__(f"{body}: {reason}")
        self.body = body


class NoList(ListError):
    """That spacecraft can be left out, while a list that cannot be used is a mistake to tell."""


def _key(spacecraft: Any) -> str:
    """The same for all the ways to write the name of a spacecraft."""
    name = "".join(c for c in str(spacecraft).lower() if c.isalnum())
    return _OTHER_NAMES.get(name, name)


def default_list(body: str, paths: list[str]) -> Optional[str]:
    """The catalog of the CMEs seen by a spacecraft, among those of SciQLop."""
    ends = ((p, p.split("//")[-2:]) for p in paths)
    return next((p for p, end in ends if len(end) == 2 and end[0].lower() == _LISTS and _key(end[1]) == _key(body)), None)


def _without_overlap(cmes: list[Cme]) -> list[Cme]:
    """A CME ends at the latest a second before the next one starts, so that they stay two events."""
    ordered = sorted(cmes, key=lambda c: c.start)
    following = [*(c.start - 1 for c in ordered[1:]), np.inf]
    return [Cme(c.start, max(c.start, min(c.stop, following))) for c, following in zip(ordered, following)]


def _of(body: str, path: str, events: list[Any]) -> list[Any]:
    """A catalog can mix spacecraft. One of a single spacecraft is taken as it is: whoever chose it knows why."""
    seen_by = [e.meta.get("spacecraft") for e in events]
    others = sorted({str(name) for name in seen_by if name})
    if len(others) < 2:
        return events
    its = [e for e, name in zip(events, seen_by) if _key(name) == _key(body)]
    if not its:
        raise ListError(body, f"the catalog {catalog.shown(path)} has the CMEs of {', '.join(others)}, not its own")
    return its


def _cmes(body: str, path: str) -> list[Cme]:
    return _without_overlap([Cme(*catalog.span(e)) for e in _of(body, path, catalog.events_of(path))])


def _list_of(body: str, params: SameCmeParams) -> tuple[str, list[Cme]]:
    path = params.catalogs.get(body) or default_list(body, catalog.paths())
    if path is None:
        raise NoList(body, f'{NO_LIST} in the condition "Sees the same CME"')
    return path, _cmes(body, path)


def covered(bodies: list[str], params: SameCmeParams) -> dict[str, tuple[datetime, datetime]]:
    """When the list of each spacecraft starts and stops, for those that have one."""
    found = {}
    for body in bodies:
        try:
            _, cmes = _list_of(body, params)
        except NoList:
            continue
        found[body] = from_epoch(cmes[0].start), from_epoch(max(c.stop for c in cmes))
    return found


def usual_cmes(body: str) -> Optional[list[Cme]]:
    """Those of the usual list of a spacecraft, for who can do without them."""
    try:
        return _list_of(body, SameCmeParams())[1]
    except NoList:
        return None
    except Exception:
        log.warning("could not read the list of the CMEs of %s", body, exc_info=True)
        return None


def in_a_cme(cmes: Optional[list[Cme]], times: np.ndarray) -> Optional[np.ndarray]:
    """Whether each time is in a CME or close to one: from 24 hours before to 15 hours after, as in
    https://doi.org/10.3847/1538-4357/ae80a4. None without a list that covers them."""
    if cmes is None or times.min() < cmes[0].start - _QUIET or times.max() > max(c.stop for c in cmes) + _QUIET:
        return None
    return np.any([(times >= c.start - _BEFORE) & (times <= c.stop + _AFTER) for c in cmes], axis=0)


def _lineups() -> dict[str, list[tuple[float, str]]]:
    """The start and the CME of each row of LineupCAT, by spacecraft. Without it, no link is made by hand."""
    path = next((p for p in catalog.paths() if p.lower().endswith(f"//{_LINEUPS}")), None)
    rows: dict[str, list[tuple[float, str]]] = {}
    for event in catalog.events_of(path) if path else []:
        rows.setdefault(_key(event.meta.get("spacecraft", "")), []).append(
            (catalog.span(event)[0], str(event.meta.get("lineupcat_id", ""))))
    return rows


def _ids(cmes: list[Cme], rows: list[tuple[float, str]]) -> list[set[str]]:
    """Of LineupCAT, for each CME: those of the rows it is the nearest to."""
    starts = np.array([c.start for c in cmes])
    nearest = [(int(np.abs(starts - start).argmin()), start, id) for start, id in rows]
    return [{id for i, start, id in nearest if i == n and abs(start - c.start) <= _SAME_CME} for n, c in enumerate(cmes)]


def _linked(reference: str, here: list[Cme], partner: str, there: list[Cme]) -> tuple[set[tuple[int, int]], tuple[str, ...]]:
    try:
        rows = _lineups()
    except ConjunctionError as e:
        return set(), (f"The links made by hand are missing: {e}",)
    ours, theirs = (_ids(cmes, rows.get(_key(body), [])) for body, cmes in ((reference, here), (partner, there)))
    return {(i, j) for i, a in enumerate(ours) for j, b in enumerate(theirs) if a & b}, ()


def matched(here: list[Cme], there: list[Cme], distance_here: np.ndarray, distance_there: np.ndarray,
            linked: set[tuple[int, int]], params: SameCmeParams) -> list[Pair]:
    """At most one of the partner's CMEs for each one of the reference. Distances to the Sun are in km, NaN if unknown."""
    delays = np.array([c.start for c in there])[None, :] - np.array([c.start for c in here])[:, None]
    way = distance_there[None, :] - distance_here[:, None]
    ends = np.sort([way / params.slowest, way / params.fastest], axis=0)
    margin = params.margin * _HOUR
    possible = (delays >= ends[0] - margin) & (delays <= ends[1] + margin)
    misfit = np.abs(delays - ends.mean(axis=0))
    taken = {j for _, j in linked}
    pairs = []
    for i in range(len(here)):
        by_hand = [j for j in range(len(there)) if (i, j) in linked]
        fitting = [] if params.by_hand_only else [j for j in np.flatnonzero(possible[i]).tolist() if j not in taken]
        chosen = by_hand or fitting
        if chosen:
            best = min(chosen, key=lambda j: misfit[i, j] if np.isfinite(misfit[i, j]) else np.inf)
            pairs.append(Pair(i, best, BY_HAND if by_hand else FITS, len(chosen)))
    return pairs


def _positions(orbit: OrbitLike, cmes: list[Cme]) -> np.ndarray:
    return orbit(np.array([c.start for c in cmes]), FRAME)


def _day(epoch: float) -> str:
    return f"{from_epoch(epoch):%Y-%m-%d}"


def _in_period(body: str, cmes: list[Cme], start: float, stop: float, reach: float = 0.0) -> tuple[list[Cme], tuple[str, ...]]:
    """Those of the period, or up to `reach` from it, and a warning when the list does not cover it: no CME listed does not
    mean no CME."""
    first, last = cmes[0].start, max(c.stop for c in cmes)
    inside = [c for c in cmes if c.stop > start - reach and c.start < stop + reach]
    if not inside:
        raise NoList(body, f"its list has no CME in this period; it goes from {_day(first)} to {_day(last)}")
    beyond = first > start + _QUIET or last < stop - _QUIET
    return inside, ((f"{body}: its list of CMEs goes from {_day(first)} to {_day(last)}, nothing is known outside",) if beyond else ())


def _travel_speed(way: float, delay: float) -> dict[str, float]:
    known = abs(way) > _SHORT_WAY * AU_KM and 0 < way / _TOO_FAST / delay < 1 if delay else False
    return {"travel_speed_km_s": float(way / delay)} if known else {}


def same_cme(reference: OrbitLike, partner: OrbitLike, times: np.ndarray, params: SameCmeParams) -> Evaluation:
    here_path, here = _list_of(reference.body, params)
    there_path, there = _list_of(partner.body, params)
    if all(c.stop <= c.start for c in here):
        raise ListError(reference.body, f"the events of {catalog.shown(here_path)} are instants, a list with the start and the stop "
                                        "of each CME is needed")
    here, late_here = _in_period(reference.body, here, times[0], times[-1])
    there, late_there = _in_period(partner.body, there, times[0], times[-1], reach=_LONGEST_WAY)
    distance_here, distance_there = norm(_positions(reference, here)), norm(_positions(partner, there))
    linked, no_links = _linked(reference.body, here, partner.body, there)

    def listed(pair: Pair) -> Listed:
        a, b = here[pair.here], there[pair.there]
        details: dict[str, Any] = {"link": _said(pair), "candidates": pair.candidates, "reference_list": here_path, "partner_list": there_path}
        speed = _travel_speed(distance_there[pair.there] - distance_here[pair.here], b.start - a.start)
        return Listed(a.start, a.stop, b.start, b.stop, details | speed)

    found = tuple(listed(p) for p in matched(here, there, distance_here, distance_there, linked, params) if here[p.here].stop > here[p.here].start)
    partner_times = seen_at(found, times)
    return Evaluation(angle(reference(times, FRAME), partner(partner_times, FRAME)), partner_times=partner_times, listed=found,
                      warnings=(*late_here, *late_there, *no_links))


SAME_CME = Condition(
    id="sciqlop_conjunctions.same_cme", label="Sees the same CME",
    description="A CME of the reference's list is also in the partner's. Links made by hand come from LineupCAT, 2020 to 2024. The "
                "others are only possible: the CME arrives when it could, and about half of these are coincidences.",
    quantity="Angle", unit="deg", default_limit=Limit(max=35), evaluate=same_cme, params=SameCmeParams,
    details={"link": "Same CME", "travel_speed_km_s": "Speed between the two (km/s)"},
    otherwise="no CME listed at both can be the same")
