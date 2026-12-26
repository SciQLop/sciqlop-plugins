"""From a search to its events. Orbits come from the caller, so nothing here knows where they are from."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from functools import reduce
from typing import Any, Callable, Mapping, Optional, Sequence

import numpy as np
from pydantic import BaseModel, ValidationError

from .intervals import Span, drop_short, intersect, merge, spans_within
from .model import (BodyError, Condition, ConditionUse, ConjunctionError, Curves, Evaluation, Event, InvalidSearch, Limit, Listed,
                    OrbitLike, Search, SearchResult, from_epoch, seen_at)
from .orbits import STEP

Orbits = Callable[[str], OrbitLike]
_DAY = 86400.0
_YEAR = 365.25 * _DAY
_LONGEST = 200 * _YEAR
_FIRST_VARIANTS, _MOST_VARIANTS = 9, 400


@dataclass(frozen=True)
class _Check:
    """A condition with the limit and parameters of one search."""
    condition: Condition
    limit: Limit
    params: BaseModel
    key: str  # what its event attributes start with


@dataclass(frozen=True)
class _Outcome:
    """What the most favourable of the parameters tried gave at each time."""
    value: np.ndarray
    partner_times: Optional[np.ndarray]
    variant: np.ndarray  # index in `variants`
    worst_margin: np.ndarray  # how far inside the limit the least favourable was, NaN if one is unknown
    variants: Sequence[BaseModel]
    too_coarse: bool = False
    listed: Optional[tuple[Listed, ...]] = None
    warnings: tuple[str, ...] = ()

    def seen_at_partner(self, times: np.ndarray, when: list[float]) -> np.ndarray:
        return _at(when, times, self.partner_times) if self.listed is None else seen_at(self.listed, np.array(when))

    def ranges(self) -> list[str]:
        """The parameters that change from one variant to another."""
        first, *others = (v.model_dump(mode="json") for v in self.variants)
        return [name for name, value in first.items() if any(o[name] != value for o in others)]


class _Recorded:
    """An orbit that knows whose it is, and remembers when it was asked for a position it doesn't have."""

    def __init__(self, body: str, orbit: OrbitLike):
        self.body = body
        self._orbit = orbit
        self.missing: list[Span] = []

    def __call__(self, times: np.ndarray, frame: str) -> np.ndarray:
        positions = self._orbit(times, frame)
        unknown = np.isnan(positions).any(axis=1) & np.isfinite(times)
        edges = np.diff(np.concatenate(([0], unknown.astype(int), [0])))
        self.missing += [Span(float(times[first]), float(times[after - 1]))
                         for first, after in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))]
        return positions


def _wins(limit: Limit, b: np.ndarray, a: np.ndarray) -> np.ndarray:
    """Where b is more favourable than a: deeper inside the limit or, when both are inside, smaller if that is better."""
    margin_a, margin_b = limit.margin(a), limit.margin(b)
    both_inside = (margin_a >= 0) & (margin_b >= 0)
    deeper = (margin_b > margin_a) | (np.isnan(margin_a) & ~np.isnan(margin_b))
    return deeper if limit.max is None else np.where(both_inside, b < a, deeper)


def _more_favourable(limit: Limit, a: _Outcome, b: _Outcome) -> _Outcome:
    b_wins = _wins(limit, b.value, a.value)
    partner_times = None if a.partner_times is None else np.where(b_wins, b.partner_times, a.partner_times)
    return replace(a, value=np.where(b_wins, b.value, a.value), partner_times=partner_times,
                   variant=np.where(b_wins, b.variant, a.variant),
                   worst_margin=np.minimum(a.worst_margin, b.worst_margin))


def _params(condition: Condition, use: ConditionUse) -> BaseModel:
    try:
        return condition.params.model_validate(use.params)
    except ValidationError as e:
        raise InvalidSearch(f"wrong parameters for {condition.id}: {e}") from e


def attribute_keys(search: Search, conditions: Mapping[str, Condition]) -> dict[str, str]:
    """What the event attributes of each condition start with: its short name, unless two conditions share it."""
    names = Counter(conditions[u.id].short_name for u in search.conditions)
    return {u.id: conditions[u.id].short_name if names[conditions[u.id].short_name] == 1 else u.id.replace(".", "_")
            for u in search.conditions}


def partner_prefix(search: Search, partner: str) -> str:
    """What the attributes about one partner start with, when an event is about several."""
    return _named_prefix(partner) if search.match == "all" else ""


def _named_prefix(partner: str) -> str:
    return f"{partner.replace(' ', '_')}_"


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def partner_interval(event: Event, prefix: str) -> tuple[float, float]:
    """When the event is seen at the partner: later or earlier than at the reference if the condition has a delay."""
    longer = tuple(p for p in map(_named_prefix, event.partners) if p.startswith(prefix) and p != prefix)  # Mars, Mars Express
    names = [n for n in event.attributes if n.startswith(prefix) and n.endswith("partner_start") and not n.startswith(longer)]
    if not names:
        return event.start.timestamp(), event.stop.timestamp()
    return _epoch(event.attributes[names[0]]), _epoch(event.attributes[names[0].removesuffix("start") + "stop"])


def _checks(search: Search, conditions: Mapping[str, Condition]) -> list[_Check]:
    unknown = [u.id for u in search.conditions if u.id not in conditions]
    if unknown:
        raise InvalidSearch(f"no condition named {', '.join(unknown)}; available: {', '.join(sorted(conditions))}")
    keys = attribute_keys(search, conditions)

    def check(use: ConditionUse) -> _Check:
        condition = conditions[use.id]
        return _Check(condition, use.limit or condition.default_limit, _params(condition, use), keys[use.id])

    return [check(use) for use in search.conditions]


def _times(search: Search) -> np.ndarray:
    start, stop = search.start.timestamp(), search.stop.timestamp()
    if stop - start > _LONGEST:  # 3DView knows 153 years of the planets
        raise InvalidSearch(f"the period is longer than {_LONGEST / _YEAR:.0f} years")
    times = np.append(np.arange(start, stop, STEP), stop)
    times.setflags(write=False)  # shared by all conditions: one changing it in place would move every event
    return times


def _one_number_per_time(given: Any, times: np.ndarray) -> np.ndarray:
    array = np.asarray(given)
    if array.dtype.kind in "mM":
        raise TypeError("it gave dates or durations: use numbers, and epoch seconds for times")
    if array.shape != times.shape:
        raise ValueError(f"it gave an array of shape {array.shape} for {len(times)} times")
    numbers = array.astype(float)
    if np.isinf(numbers).any():
        raise ValueError("it gave infinite numbers: use NaN where the number is unknown")
    return numbers


def _checked(evaluation: Evaluation, times: np.ndarray) -> Evaluation:
    partner_times = evaluation.partner_times
    return Evaluation(_one_number_per_time(evaluation.value, times),
                      None if partner_times is None else _one_number_per_time(partner_times, times),
                      evaluation.listed, evaluation.warnings)


def _variants_needed(limit: Limit, largest: Optional[float], largest_step: float, count: int) -> int:
    """How many variants keep the number from jumping over the limit between two of them."""
    top = largest if limit.max is None else limit.max
    width = abs(limit.min) if top is None else top - (limit.min or 0)
    wanted = max(width / 2, 1e-9)
    return count if largest_step <= wanted else int(min((count - 1) * largest_step / wanted, 1e6)) + 2


def _try_all(check: _Check, variants: Sequence[BaseModel], evaluate: Callable[[BaseModel], Evaluation]
             ) -> tuple[_Outcome, float]:
    """The most favourable outcome, and the largest change of the number from one variant to the next."""
    best, previous, largest_step = None, None, 0.0
    for index, params in enumerate(variants):
        given = evaluate(params)
        outcome = _Outcome(given.value, given.partner_times, np.full(len(given.value), index),
                           check.limit.margin(given.value), variants, listed=given.listed, warnings=given.warnings)
        if previous is not None:
            steps = np.abs(given.value - previous)
            largest_step = max(largest_step, float(np.max(steps, initial=0.0, where=np.isfinite(steps))))
        best = outcome if best is None else _more_favourable(check.limit, best, outcome)
        previous = given.value
    # outside the limit for the known variants, but one is unknown: it may be inside
    undecided = np.isnan(best.worst_margin) & (check.limit.margin(best.value) < 0)
    return replace(best, value=np.where(undecided, np.nan, best.value)), largest_step


def _try_enough(check: _Check, evaluate: Callable[[BaseModel], Evaluation]) -> _Outcome:
    variants = check.condition.variants(check.params, _FIRST_VARIANTS)
    outcome, largest_step = _try_all(check, variants, evaluate)
    needed = _variants_needed(check.limit, check.condition.largest, largest_step, len(variants))
    more = check.condition.variants(check.params, min(needed, _MOST_VARIANTS))
    if needed == len(variants) or len(more) <= len(variants):  # enough, or a fixed list
        return outcome
    return replace(_try_all(check, more, evaluate)[0], too_coarse=len(more) < needed)


def _evaluate(check: _Check, reference: OrbitLike, partner: OrbitLike, times: np.ndarray) -> _Outcome:
    try:
        return _try_enough(check, lambda params: _checked(
            check.condition.evaluate(reference, partner, times, params), times))
    except ConjunctionError:
        raise
    except Exception as e:
        raise ConjunctionError(f"condition {check.condition.id} failed: {e}") from e


def _evaluate_all(checks: list[_Check], reference: OrbitLike, partner: OrbitLike, times: np.ndarray) -> list[_Outcome]:
    return [_evaluate(check, reference, partner, times) for check in checks]


def _evaluate_partners(search: Search, checks: list[_Check], orbits: Mapping[str, OrbitLike], times: np.ndarray,
                       all_needed: bool) -> tuple[dict[str, list[_Outcome]], list[BodyError]]:
    """The evaluations of each partner, and the errors of those without an orbit or a list. Raises when too few are left."""
    evaluations, errors = {}, []
    for partner in search.partners:
        try:
            evaluations[partner] = _evaluate_all(checks, orbits[search.reference], orbits[partner], times)
        except BodyError as e:
            if e.body != partner or all_needed:
                raise
            errors.append(e)
    if not evaluations:
        raise errors[0]
    return evaluations, errors


def _whole_intervals(check: _Check, outcome: _Outcome, times: np.ndarray) -> list[Span]:
    """The listed ones that are within the limit at some time, cut only by the period."""
    def holds(span: Span) -> bool:
        return bool(check.limit.margin(np.array([_closest(check, outcome, times, span)[0]]))[0] >= 0)
    first, last = float(times[0]), float(times[-1])
    spans = [Span(max(i.start, first), min(i.stop, last), i.start < first, i.stop > last) for i in outcome.listed]
    return [s for s in spans if s.stop > s.start and np.isfinite(outcome.value).any() and holds(s)]


def _holds(check: _Check, outcome: _Outcome, times: np.ndarray) -> list[Span]:
    if outcome.listed is None:
        return spans_within(times, check.limit.margin(outcome.value))
    return _whole_intervals(check, outcome, times)


def _matches(checks: list[_Check], evaluations: list[_Outcome], times: np.ndarray) -> list[Span]:
    return reduce(intersect, (_holds(c, e, times) for c, e in zip(checks, evaluations)))


def _iso(epoch: float) -> str:
    return _datetime(epoch).isoformat().replace("+00:00", "Z")


def _datetime(epoch: float) -> datetime:
    return from_epoch(round(epoch, 3))


def _at(when: list[float], times: np.ndarray, numbers: np.ndarray) -> np.ndarray:
    known = np.isfinite(numbers)
    return np.interp(when, times[known], numbers[known])


def _closest(check: _Check, evaluation: _Outcome, times: np.ndarray, span: Span) -> tuple[float, float]:
    """The most favourable value in the span and its time. The edges count too: a span can be shorter than a step.
    A listed interval counts as it starts: nothing is guessed from outside it, where the partner is seen at another time."""
    inside = (times >= span.start) & (times <= span.stop)
    first = np.flatnonzero(inside & np.isfinite(evaluation.value))
    if evaluation.listed is not None and len(first):
        return float(evaluation.value[first[0]]), span.start
    when = np.concatenate((times[inside], [span.start, span.stop]))
    numbers = np.concatenate((evaluation.value[inside], _at([span.start, span.stop], times, evaluation.value)))
    best = check.limit.best(numbers)
    return float(numbers[best]), float(when[best])


def _range_attributes(check: _Check, outcome: _Outcome, times: np.ndarray, span: Span) -> dict[str, Any]:
    """The value of a parameter known within a range that the event needs as it starts and as it stops, and whether
    any value would do at some time in between."""
    if len(outcome.variants) == 1:
        return {}
    inside = (times >= span.start) & (times <= span.stop)
    usable = np.flatnonzero(inside) if inside.any() else np.arange(len(times))  # the sample before may need another one
    needed = {edge: outcome.variants[outcome.variant[usable[np.abs(times[usable] - when).argmin()]]].model_dump(mode="json")
              for edge, when in (("start", span.start), ("stop", span.stop))}
    return {f"{check.key}_{edge}_{name}": best[name] for edge, best in needed.items() for name in outcome.ranges()} | {
        f"{check.key}_whole_range": bool((outcome.worst_margin[inside] >= 0).any())}


def _listed_attributes(check: _Check, outcome: _Outcome, span: Span) -> dict[str, Any]:
    """Of the listed interval that covers most of the event."""
    if not outcome.listed:
        return {}
    most = max(outcome.listed, key=lambda i: min(i.stop, span.stop) - max(i.start, span.start))
    return {f"{check.key}_{name}": value for name, value in most.attributes.items()}


def _partner_span(evaluation: _Outcome, times: np.ndarray, span: Span) -> tuple[float, float]:
    """From when to when the partner sees the event. Not always in the order of the reference: it can pass over a source the other way."""
    ends = evaluation.seen_at_partner(times, [span.start, span.stop])
    if evaluation.listed is not None:
        return float(ends[0]), float(ends[1])
    inside = evaluation.partner_times[(times >= span.start) & (times <= span.stop)]
    return float(np.nanmin([*ends, *inside])), float(np.nanmax([*ends, *inside]))


def _partner_attributes(checks: list[_Check], evaluations: list[_Outcome], times: np.ndarray, span: Span
                        ) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    several_delays = sum(e.partner_times is not None for e in evaluations) > 1
    for check, evaluation in zip(checks, evaluations):
        value, when = _closest(check, evaluation, times, span)
        attributes |= {f"{check.key}_closest": value, f"{check.key}_closest_time": _iso(when)}
        attributes |= _range_attributes(check, evaluation, times, span) | _listed_attributes(check, evaluation, span)
        if evaluation.partner_times is not None and np.isfinite(evaluation.partner_times).any():
            start, stop = _partner_span(evaluation, times, span)
            prefix = f"{check.key}_" if several_delays else ""
            attributes |= {f"{prefix}partner_start": _iso(start), f"{prefix}partner_stop": _iso(stop)}
    return attributes


def _partner_at_best(checks: list[_Check], evaluations: Mapping[str, list[_Outcome]], times: np.ndarray, span: Span
                     ) -> dict[str, float]:
    """When each partner sees what the reference sees at the best time, which is that of the first condition with the
    first partner. Like the interval at the partner, it is that of the first condition with a delay."""
    _, best = _closest(checks[0], next(iter(evaluations.values()))[0], times, span)
    delayed = {partner: next((e for e in its if e.partner_times is not None and np.isfinite(e.partner_times).any()), None)
               for partner, its in evaluations.items()}
    return {partner: best if there is None else float(there.seen_at_partner(times, [best])[0]) for partner, there in delayed.items()}


def _end_of_day(now: datetime) -> datetime:
    return now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)


def _has_gap(evaluations: Mapping[str, list[_Outcome]], times: np.ndarray, span: Span) -> bool:
    """Whether a number or a partner's time is unknown somewhere in the span, which merging can put there."""
    inside = (times >= span.start) & (times <= span.stop)
    arrays = (a for its in evaluations.values() for e in its for a in (e.value, e.partner_times) if a is not None)
    return any(bool(np.isnan(a[inside]).any()) for a in arrays)


def _event(search: Search, checks: list[_Check], evaluations: Mapping[str, list[_Outcome]], times: np.ndarray,
           span: Span, known_until: datetime) -> Event:
    partners = tuple(evaluations)
    attributes: dict[str, Any] = {
        "search": search.name, "reference": search.reference, "partners": ", ".join(partners),
        "truncated": span.cut_start or span.cut_stop, "has_gap": _has_gap(evaluations, times, span),
        "predicted": _datetime(span.stop) > known_until}
    for check in checks:
        attributes |= {f"{check.key}_{name}": value for name, value in check.params.model_dump(mode="json", exclude_none=True).items()
                       if not isinstance(value, (dict, list))}
    for partner, its_evaluations in evaluations.items():
        prefix = partner_prefix(search, partner)
        found = _partner_attributes(checks, its_evaluations, times, span)
        attributes |= {prefix + name: value for name, value in found.items()}
    attributes |= {f"{partner_prefix(search, partner)}partner_at_best": _iso(when)
                   for partner, when in _partner_at_best(checks, evaluations, times, span).items()}
    return Event(_datetime(span.start), _datetime(span.stop), partners, attributes)


def _events(search: Search, checks: list[_Check], evaluations: Mapping[str, list[_Outcome]], times: np.ndarray,
            known_until: datetime) -> list[Event]:
    """The events when every partner of `evaluations` matches at once."""
    together = reduce(intersect, (_matches(checks, e, times) for e in evaluations.values()))
    spans = drop_short(merge(together, search.merge_gap), search.min_duration)
    return [_event(search, checks, evaluations, times, span, known_until) for span in spans]


def _coarse_warnings(evaluations: Mapping[str, list[_Outcome]]) -> list[str]:
    return [f"{partner}: the range of {', '.join(o.ranges())} is too wide for so small a limit; events may be split or missed"
            for partner, its in evaluations.items() for o in its if o.too_coarse]


def _warnings(errors: list[BodyError], evaluations: Mapping[str, list[_Outcome]], orbits: Mapping[str, _Recorded]) -> tuple[str, ...]:
    given = dict.fromkeys(w for its in evaluations.values() for e in its for w in e.warnings)
    missing = (f"{body}: no orbit from {_datetime(s.start):%Y-%m-%d} to {_datetime(s.stop):%Y-%m-%d}"
               for body, orbit in orbits.items() for s in _joined(orbit.missing))
    return *map(str, errors), *given, *missing


def _joined(spans: list[Span]) -> list[Span]:
    joined: list[Span] = []
    for span in sorted(spans, key=lambda s: s.start):
        if joined and span.start - joined[-1].stop < _DAY:
            span = Span(joined[-1].start, max(joined.pop().stop, span.stop))
        joined.append(span)
    return joined


def _recorded(search: Search, orbits: Orbits) -> dict[str, _Recorded]:
    return {body: _Recorded(body, orbits(body)) for body in (search.reference, *search.partners)}


def find(search: Search, conditions: Mapping[str, Condition], orbits: Orbits,
         now: Optional[datetime] = None) -> SearchResult:
    """The intervals when the search's conditions hold. `conditions` are keyed by id; `orbits` gives a body's orbit."""
    checks = _checks(search, conditions)
    recorded, times = _recorded(search, orbits), _times(search)
    evaluations, errors = _evaluate_partners(search, checks, recorded, times, all_needed=search.match == "all")
    groups = [evaluations] if search.match == "all" else [{p: e} for p, e in evaluations.items()]
    known_until = _end_of_day(now or datetime.now(timezone.utc))
    events = [event for group in groups for event in _events(search, checks, group, times, known_until)]
    return SearchResult(search=search, events=tuple(sorted(events, key=lambda e: e.start)),
                        warnings=(*_warnings(errors, evaluations, recorded), *_coarse_warnings(evaluations)),
                        failed=tuple(e.body for e in errors), curves=_curves(checks, evaluations, times))


def _curves(checks: list[_Check], evaluations: Mapping[str, list[_Outcome]], times: np.ndarray) -> Curves:
    return {partner: {check.condition.id: (times, e.value) for check, e in zip(checks, its)}
            for partner, its in evaluations.items()}


def values(search: Search, conditions: Mapping[str, Condition], orbits: Orbits) -> tuple[Curves, tuple[str, ...]]:
    """Each condition's number against time, by partner then condition id, and the warnings.

    A partner without an orbit is left out, even when the search needs them all: the others are still worth seeing."""
    checks = _checks(search, conditions)
    recorded, times = _recorded(search, orbits), _times(search)
    evaluations, errors = _evaluate_partners(search, checks, recorded, times, all_needed=False)
    return _curves(checks, evaluations, times), _warnings(errors, evaluations, recorded)
