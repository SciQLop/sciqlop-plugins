"""What a search is made of, as plain data. Neither SciQLop nor Qt is imported here."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Callable, Literal, Mapping, Optional, Sequence

import numpy as np
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class ConjunctionError(Exception):
    pass


class InvalidSearch(ConjunctionError, ValueError):
    pass


class BodyError(ConjunctionError):
    """Something is missing for one spacecraft, its `body`. A search for any partner goes on without it."""
    body: str


class OrbitError(BodyError):
    def __init__(self, body: str, reason: str):
        super().__init__(f"could not get the orbit of {body}: {reason}")
        self.body = body


class Cancelled(ConjunctionError):
    pass


class _Data(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Limit(_Data):
    min: Optional[float] = Field(None, title="At least")
    max: Optional[float] = Field(None, title="At most")

    @model_validator(mode="after")
    def _has_bounds_in_order(self):
        if self.min is None and self.max is None:
            raise ValueError("a limit needs a min, a max or both")
        if None not in (self.min, self.max) and self.min > self.max:
            raise ValueError(f"min ({self.min}) is above max ({self.max})")
        return self

    def margin(self, values: np.ndarray) -> np.ndarray:
        """How far inside the limit each value is: negative outside, NaN where the value is."""
        above = values - (-np.inf if self.min is None else self.min)
        below = (np.inf if self.max is None else self.max) - values
        return np.minimum(above, below)

    def best(self, values: np.ndarray) -> int:
        """Index of the smallest value within the limit, or of the largest when there is only a lower bound.
        When none is within the limit, of the nearest to it."""
        margin = self.margin(values)
        within = np.where(margin >= 0, values, np.nan)
        if np.isnan(within).all():
            return int(np.nanargmax(margin))
        return int(np.nanargmax(within) if self.max is None else np.nanargmin(within))


class ConditionUse(_Data):
    id: str
    limit: Optional[Limit] = None
    params: dict[str, Any] = {}


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def as_utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def from_epoch(seconds: float) -> datetime:
    """datetime.fromtimestamp fails before 1970 on Windows: https://github.com/python/cpython/issues/80620"""
    return _EPOCH + timedelta(seconds=seconds)


def _usable_in_a_catalog_path(name: str) -> str:
    if "/" in name:
        raise ValueError("a name cannot contain '/', which separates the parts of a catalog path")
    return name


def _refuse_bare_number(t: Any) -> Any:
    """Pydantic reads "2024" as 2024 seconds after 1970."""
    try:
        float(t)
    except (TypeError, ValueError):
        return t
    raise ValueError(f"{t!r} is not a date: write it like 2024-01-01 or 2024-01-01T12:00:00")


UtcTime = Annotated[datetime, BeforeValidator(_refuse_bare_number), AfterValidator(as_utc)]
Name = Annotated[str, Field(min_length=1), AfterValidator(_usable_in_a_catalog_path)]


def _refuse_duplicates(what: str, items: list[str]) -> None:
    twice = sorted({i for i in items if items.count(i) > 1})
    if twice:
        raise ValueError(f"{what} listed twice: {', '.join(twice)}")


class Search(_Data):
    name: Name
    reference: str
    partners: tuple[str, ...] = Field(min_length=1)
    start: UtcTime
    stop: UtcTime
    match: Literal["any", "all"] = "any"
    conditions: tuple[ConditionUse, ...] = Field(min_length=1)
    merge_gap: float = Field(0.0, ge=0)
    min_duration: float = Field(0.0, ge=0)
    during: Optional[str] = None
    """The path of a SciQLop catalog: only what overlaps one of its events, as the reference sees it, is kept."""

    @model_validator(mode="after")
    def _is_consistent(self):
        if self.stop <= self.start:
            raise ValueError("stop must be after start")
        _refuse_duplicates("spacecraft", [self.reference, *self.partners])
        _refuse_duplicates("condition", [c.id for c in self.conditions])
        return self


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


OrbitLike = Callable[[np.ndarray, str], np.ndarray]
"""(epoch seconds, frame) -> (n, 3) positions in km, NaN where unknown. A condition also gets the name of the spacecraft, as `body`."""


@dataclass(frozen=True)
class Listed:
    """An interval taken from a list, when the partner sees the same thing, and what to add to the event."""
    start: float
    stop: float
    partner_start: float
    partner_stop: float
    attributes: Mapping[str, Any] = field(default_factory=dict)


def seen_at(listed: Sequence[Listed], times: np.ndarray) -> np.ndarray:
    """When the partner sees what the reference sees at `times`: exact at the ends of each interval, guessed between them."""
    if not listed:
        return np.asarray(times, dtype=float)
    delays = [(t, there - t) for i in listed for t, there in ((i.start, i.partner_start), (i.stop, i.partner_stop))]
    return times + np.interp(times, *zip(*delays))


@dataclass(frozen=True)
class Evaluation:
    """A condition's number at each time, and the time it looks at the partner when that is another one.

    With `listed`, sorted and without overlap, the condition only holds during these intervals, each kept whole."""
    value: np.ndarray
    partner_times: Optional[np.ndarray] = None
    listed: Optional[tuple[Listed, ...]] = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Condition:
    """``evaluate(reference, partner, times, params)`` gives one number per time; the condition holds
    while that number is within the limit.

    ``variants(params, count)`` lists parameters to try when one is only known within a range, `count` of them spread
    evenly over it; the condition holds if it does for any. The engine asks again for more when the number changes too
    much from one to the next.

    ``with_wind(reference, partner, times, reference_speed, partner_speed)`` gives the number for the solar wind speeds
    measured at each spacecraft, in km/s, for a condition that depends on the wind. It also gets the parameters if it has an
    argument `params`.

    ``largest`` is the largest number possible, 180 for an angle. With only a lower limit, it tells how fine the variants
    must be.

    ``details`` are the attributes of its `Listed` intervals to show in the table, and their titles. ``otherwise`` says why
    nothing was found although the number is within the limit."""
    id: str
    label: str
    description: str
    quantity: str
    unit: str
    default_limit: Limit
    evaluate: Callable[[OrbitLike, OrbitLike, np.ndarray, BaseModel], Evaluation]
    params: type[BaseModel] = NoParams
    variants: Callable[[BaseModel, int], Sequence[BaseModel]] = lambda params, count: [params]
    with_wind: Optional[Callable[..., np.ndarray]] = None
    largest: Optional[float] = None
    details: Mapping[str, str] = field(default_factory=dict)
    otherwise: str = ""

    @property
    def short_name(self) -> str:
        return self.id.rsplit(".", 1)[-1]


@dataclass(frozen=True)
class Event:
    start: datetime
    stop: datetime
    partners: tuple[str, ...]
    attributes: dict[str, Any]


def seen_as_cme(event: Event) -> bool:
    return any(name.endswith("same_cme_link") for name in event.attributes)


def seen_as_same_source(event: Event) -> bool:
    return any(name.endswith("same_source_closest") for name in event.attributes)


Curves = Mapping[str, Mapping[str, tuple[np.ndarray, np.ndarray]]]
"""Times and numbers, by partner then condition id."""


@dataclass(frozen=True)
class SearchResult:
    search: Search
    events: tuple[Event, ...]
    warnings: tuple[str, ...]
    failed: tuple[str, ...]
    curves: Curves = field(default_factory=dict, repr=False, compare=False)

    def renamed(self, name: str) -> SearchResult:
        search = Search.model_validate({**self.search.model_dump(), "name": name})
        events = tuple(replace(e, attributes={**e.attributes, "search": name}) for e in self.events)
        return replace(self, search=search, events=events)

    def save(self, path: Optional[str] = None, replace: bool = False) -> str:
        """Saves the events as a SciQLop catalog and returns its path, by default named after the search."""
        from .catalog import save_result
        return save_result(self, path, replace)
