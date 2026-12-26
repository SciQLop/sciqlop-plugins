"""What a notebook gets as `plugins.sciqlop_conjunctions`, and what the UI will be built on."""
from __future__ import annotations

import dataclasses
import logging
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Callable, Mapping, Optional, Sequence

import numpy as np

from . import catalog, cme, engine, measurements, wind_checks
from .footpoints import with_feet
from .model import (Cancelled, Condition, ConditionUse, ConjunctionError, Evaluation, InvalidSearch, Limit, OrbitLike,
                    Search, SearchResult, from_epoch)
from .orbits import CHUNK, CircularOrbit, ThreeDViewOrbits, bodies_3dview
from .places import with_places

if TYPE_CHECKING:
    from speasy.products.variable import SpeasyVariable

log = logging.getLogger(__name__)

MockOrbits = Mapping[str, OrbitLike]


def _mock_source(orbits: MockOrbits) -> engine.Orbits:
    def orbit(body: str) -> OrbitLike:
        if body not in orbits:
            raise InvalidSearch(f"no orbit given for {body!r}; given: {', '.join(orbits)}")
        return orbits[body]
    return orbit


def _cancellable(orbits: engine.Orbits, cancel: Optional[Callable[[], bool]]) -> engine.Orbits:
    """The same orbits, that ask whether to stop each time a condition needs a position."""
    if cancel is None:
        return orbits

    def orbit(body: str) -> OrbitLike:
        position = orbits(body)

        def checked(times: np.ndarray, frame: str) -> np.ndarray:
            if cancel():
                raise Cancelled("the search was cancelled")
            return position(times, frame)
        return checked
    return orbit


def _expected_chunks(search: Search) -> int:
    first, last = search.start.timestamp() // CHUNK, search.stop.timestamp() // CHUNK
    return int(last - first + 1) * (1 + len(search.partners))


def _after_each_chunk(expected: int, progress: Optional[Callable[[float], None]],
                      cancel: Optional[Callable[[], bool]]) -> Callable[[], None]:
    done = 0

    def on_chunk() -> None:
        nonlocal done
        done += 1
        if cancel is not None and cancel():
            raise Cancelled("the search was cancelled")
        # a delayed condition fetches a little more than expected: stay under 1 until the search is over
        if progress is not None and done < expected:
            progress(done / expected)
    return on_chunk


def _logged(warnings: tuple[str, ...], source: engine.Orbits) -> tuple[str, ...]:
    """The search's warnings and those of the source of orbits, once logged."""
    every = (*warnings, *getattr(source, "warnings", ()))
    for warning in every:
        log.warning(warning)
    return every


def _variable(condition: Condition, times: np.ndarray, numbers: np.ndarray) -> SpeasyVariable:
    from speasy.core.data_containers import DataContainer, VariableTimeAxis
    from speasy.products.variable import SpeasyVariable
    return SpeasyVariable(axes=[VariableTimeAxis(values=(times * 1e9).astype("datetime64[ns]"))],
                          values=DataContainer(numbers[:, None], name=condition.quantity,
                                               meta={"UNITS": condition.unit, "FIELDNAM": condition.label}),
                          columns=[condition.quantity])


class ConjunctionsApi:
    """Find when spacecraft are in a given configuration, and save it as a catalog.

    Must stay a plain object: SciQLop runs the calls notebooks make to a QObject plugin on the GUI thread,
    so a search would freeze the window.

    Each condition has a shortcut named after it: `radial_alignment(max=5)`, `same_plasma(wind_speed=350)`."""

    Search = Search
    Limit = Limit
    Condition = Condition
    Evaluation = Evaluation
    CircularOrbit = CircularOrbit

    def __init__(self, extension_point):
        self._extension_point = extension_point

    def __getattr__(self, name: str) -> Callable[..., ConditionUse]:
        if not name.startswith("_") and self._named(name):
            return partial(self.condition, name)
        raise AttributeError(f"no function or condition named {name!r}")

    def __dir__(self):
        return [*super().__dir__(), *(c.short_name for c in self.conditions())]

    def _named(self, name: str) -> list[Condition]:
        exact = [c for c in self.conditions() if c.id == name]
        return exact or [c for c in self.conditions() if c.short_name == name]

    def _by_id(self) -> dict[str, Condition]:
        return {c.id: c for c in self.conditions()}

    def conditions(self) -> list[Condition]:
        """The conditions a search can use, with their description, default limit and parameters."""
        return self._extension_point.list()

    def condition(self, id: str, min: Optional[float] = None, max: Optional[float] = None, **params) -> ConditionUse:
        """A condition for a search, by id or short name. Without min nor max, its default limit is used."""
        candidates = self._named(id)
        if len(candidates) != 1:
            problem = "several conditions are" if candidates else "no condition is"
            among = candidates or self.conditions()
            raise InvalidSearch(f"{problem} named {id!r}; use one of: {', '.join(c.id for c in among)}")
        limit = None if min is None and max is None else Limit(min=min, max=max)
        return ConditionUse(id=candidates[0].id, limit=limit, params=params)

    def register_condition(self, condition: Condition) -> Condition:
        """Adds a condition, or replaces the one with the same id, so a notebook cell can be run again."""
        from SciQLop.core.extensions import contribute_taking_over, current_owner
        from SciQLop.user_api.threading import invoke_on_main_thread
        return invoke_on_main_thread(contribute_taking_over, self._extension_point, condition, log, current_owner())

    def bodies(self) -> dict[str, tuple[datetime, datetime]]:
        """The spacecraft, planets and comets 3DView can locate, and when."""
        return {body: tuple(from_epoch(t) for t in coverage)
                for body, coverage in bodies_3dview().items()}

    def cme_lists(self, bodies: Sequence[str], catalogs: Mapping[str, str] = {}) -> dict[str, tuple[datetime, datetime]]:
        """When the list of CMEs of each spacecraft starts and stops, for those that have one. `catalogs` gives yours,
        by spacecraft. Blocks while they load."""
        return cme.covered(bodies, cme.SameCmeParams(catalogs=dict(catalogs)))

    def reload_bodies(self) -> None:
        """Asks 3DView again, when it was down as Speasy started. Blocks."""
        import speasy
        speasy.update_inventories()

    def find(self, search: Search, orbits: Optional[MockOrbits] = None,
             progress: Optional[Callable[[float], None]] = None,
             cancel: Optional[Callable[[], bool]] = None) -> SearchResult:
        """The events when the search's conditions hold. Blocks: don't call it on the GUI thread.

        `orbits` replaces 3DView, to try things on made-up orbits. `progress` gets a fraction from 0 to 1 and
        `cancel` is asked whether to stop, each time a piece of orbit has been fetched or a position is needed."""
        source = _mock_source(orbits) if orbits is not None else ThreeDViewOrbits(
            on_chunk=_after_each_chunk(_expected_chunks(search), progress, cancel))
        wanted = catalog.intervals(search.during) if search.during else None
        result = engine.find(search, self._by_id(), _cancellable(source, cancel))
        if wanted is not None:
            result = dataclasses.replace(result, events=catalog.overlapping(result.events, wanted))
        result = with_feet(with_places(dataclasses.replace(result, warnings=_logged(result.warnings, source)), _cancellable(source, cancel)))
        if progress is not None:
            progress(1.0)
        return result

    def load(self, path: str, orbits: Optional[MockOrbits] = None, progress: Optional[Callable[[float], None]] = None,
             cancel: Optional[Callable[[], bool]] = None) -> SearchResult:
        """The events of a catalog saved by a search, as they are now, with that search and its curves.
        What was changed by hand since is kept. Blocks, like find."""
        saved = catalog.saved_result(path)
        source = _mock_source(orbits) if orbits is not None else ThreeDViewOrbits(
            on_chunk=_after_each_chunk(_expected_chunks(saved.search), progress, cancel))
        curves, warnings = engine.values(saved.search, self._by_id(), _cancellable(source, cancel))
        lost = {partner for event in saved.events for partner in event.partners} - set(curves)
        if lost or not curves:
            raise ConjunctionError(f"cannot show {path!r}: {'; '.join(warnings)}")
        return dataclasses.replace(saved, curves=curves, warnings=(*saved.warnings, *_logged(warnings, source)))

    def with_measured_wind(self, result: SearchResult, orbits: Optional[MockOrbits] = None,
                           cancel: Callable[[], bool] = lambda: False) -> SearchResult:
        """The same events, with the median solar wind speed really measured at each spacecraft, which fraction of
        the event was measured, and whether the conditions still hold with these speeds. Hourly data from CDAWeb,
        or SPAN-i at Parker Solar Probe when there is none. For winds from the same source, also how many hours they look alike.
        Blocks, like find."""
        source = _mock_source(orbits) if orbits is not None else ThreeDViewOrbits()
        known, orbit = self._by_id(), _cancellable(source, cancel)
        measured = measurements.with_measured_wind(result, conditions=known, orbits=orbit, cancel=cancel)
        measured = wind_checks.with_checks(measured, known, orbit, cancel=cancel)
        for warning in measured.warnings[len(result.warnings):]:
            log.warning(warning)
        return with_feet(measured)

    def values(self, search: Search, orbits: Optional[MockOrbits] = None) -> dict[str, dict[str, SpeasyVariable]]:
        """Each condition's number against time, by partner then condition id: shows why an event was found or not."""
        source = _mock_source(orbits) if orbits is not None else ThreeDViewOrbits()
        by_id = self._by_id()
        curves, warnings = engine.values(search, by_id, source)
        _logged(warnings, source)
        return {partner: {id: _variable(by_id[id], *numbers) for id, numbers in by_condition.items()}
                for partner, by_condition in curves.items()}
