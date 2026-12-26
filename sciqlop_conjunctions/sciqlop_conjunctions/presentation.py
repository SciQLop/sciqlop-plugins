"""What the panel shows of a search, as text and plain data. No Qt here."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from html import escape
from typing import Any, Callable, Mapping, Optional

import numpy as np
from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo

from .cme import BY_HAND
from .engine import attribute_keys, partner_interval, partner_prefix
from .footpoints import Foot
from .model import Condition, Event, Limit, Search, SearchResult, from_epoch, seen_as_cme
from .places import Place, best_time
from .same_source import SAME_SOURCE

Conditions = Mapping[str, Condition]

_NOTES = {"truncated": "cut by the period or missing data", "has_gap": "orbit missing inside", "predicted": "prediction"}


@dataclass(frozen=True)
class Cell:
    text: str
    key: Any  # what the column sorts on
    warning: str = ""  # why not to trust it


@dataclass(frozen=True)
class Column:
    title: str
    attributes: tuple[str, ...] = ()  # of the event, after the partner's prefix
    cell: Optional[Callable[[Search, Event], Cell]] = None  # for what is not the values of attributes
    explained: str = ""  # what a short title means

    @property
    def full_title(self) -> str:
        return self.explained or self.title


def number(value: Any) -> str:
    """Three digits: an orbit every 10 minutes gives no more."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if 0 < abs(value) < 0.001:
        return "< 0.001" if value > 0 else "> -0.001"
    return f"{value:.0f}" if abs(value) >= 100 else f"{value:.3g}"


def unit_of(field: FieldInfo) -> str:
    extra = field.json_schema_extra
    return str(extra.get("unit", "")) if isinstance(extra, Mapping) else ""


def _with_unit(title: str, unit: Optional[str]) -> str:
    return f"{title} ({unit})" if unit else title


def _in_a_sentence(label: str) -> str:
    """Without the capital of its first word, but with those of a name or an acronym."""
    return label[:1].lower() + label[1:]


def duration(seconds: float) -> str:
    for unit, size in (("d", 86400.0), ("h", 3600.0)):
        if seconds >= 2 * size:
            return f"{seconds / size:.1f} {unit}"
    return f"{seconds / 60:.1f} min"


def limit_text(limit: Limit, unit: str) -> str:
    if limit.min is None:
        return f"at most {limit.max:g} {unit}"
    if limit.max is None:
        return f"at least {limit.min:g} {unit}"
    return f"from {limit.min:g} to {limit.max:g} {unit}"


def limit_title(condition: Condition, limit: Limit) -> str:
    both = None not in (limit.min, limit.max)
    text = limit_text(limit, condition.unit).rstrip()
    return f"{condition.label}: {condition.quantity.lower()} {text} (red line{'s' if both else ''})"


def _partners_text(search: Search) -> str:
    return ", ".join(search.partners) if len(search.partners) <= 3 else f"{len(search.partners)} others"


def _during_text(search: Search) -> str:
    return f", during {_catalog_name(search)}" if search.during else ""


def _catalog_name(search: Search) -> str:
    return search.during.rsplit("//", 1)[-1]


def default_name(search: Search, conditions: Conditions) -> str:
    labels = ", ".join(_in_a_sentence(conditions[use.id].label) for use in search.conditions)
    return f"{search.reference} with {_partners_text(search)} - {labels}{_during_text(search)}".replace("/", "-")


def _range_columns(condition: Condition, key: str, events: tuple[Event, ...], prefix: str) -> list[Column]:
    fields = condition.params.model_fields.items()
    return [Column(_with_unit(f"{f.title or name} needed, start to stop", unit_of(f)), (f"{key}_start_{name}", f"{key}_stop_{name}"))
            for name, f in fields if events and f"{prefix}{key}_start_{name}" in events[0].attributes]


def _agrees(event: Event, name: str) -> bool:
    agrees = name.removesuffix("_with_measured_wind") + "_measured_wind_agrees"
    return all(value for attribute, value in event.attributes.items() if attribute.endswith(agrees))


def _confirmed_columns(title: str, condition: Condition, key: str, events: tuple[Event, ...]) -> list[Column]:
    name = f"{key}_with_measured_wind"
    if not any(attribute.endswith(name) for event in events for attribute in event.attributes):
        return []

    def cell(search: Search, event: Event) -> Cell:
        known = [event.attributes.get(partner_prefix(search, p) + name) for p in event.partners]
        return Cell(" / ".join("not known" if v is None else number(v) for v in known),
                    float("inf") if known[0] is None else known[0], "" if _agrees(event, name) else "Outside the limit")
    return [Column(_with_unit(title, condition.unit), cell=cell)]


def _lead(condition: Condition, shared: bool, text: str) -> str:
    """Starts a title, with the condition's name when two conditions give the same quantity."""
    return f"{condition.label}: {text}" if shared else text[0].upper() + text[1:]


def _detail_columns(condition: Condition, key: str) -> list[Column]:
    """What a condition says of its listed intervals, one value per partner."""
    def column(title: str, attribute: str) -> Column:
        def cell(search: Search, event: Event) -> Cell:
            known = [event.attributes.get(f"{partner_prefix(search, p)}{key}_{attribute}") for p in event.partners]
            texts = ["not known" if v is None else number(v) for v in known]
            return Cell(" / ".join(texts), texts[0] if isinstance(known[0], str) else -1.0 if known[0] is None else known[0])
        return Column(title, cell=cell)
    return [column(title, attribute) for attribute, title in condition.details.items()]


def _condition_columns(result: SearchResult, conditions: Conditions) -> list[Column]:
    used = [conditions[use.id] for use in result.search.conditions]
    keys = attribute_keys(result.search, conditions)
    shared = len({c.quantity for c in used}) < len(used)
    prefix = partner_prefix(result.search, result.search.partners[0])
    found = []
    for use, c in zip(result.search.conditions, used):
        extreme = "largest" if (use.limit or c.default_limit).max is None else "smallest"
        quantity = c.quantity.lower()
        shown = quantity if c.details else f"{extreme} {quantity}"  # a listed interval has that of its start
        found += [Column(_with_unit(_lead(c, shared, shown), c.unit), (f"{keys[c.id]}_closest",)),
                  *_detail_columns(c, keys[c.id]),
                  *_range_columns(c, keys[c.id], result.events, prefix),
                  *_confirmed_columns(_lead(c, shared, f"{quantity} with the measured wind"), c, keys[c.id], result.events)]
    return found


def _measured_text(event: Event, start: str) -> str:
    fraction = event.attributes.get(f"{start}_measured_fraction")
    if fraction is None:
        return "not known"
    if fraction == 0:
        return "none"
    speed, instrument = number(event.attributes[f"{start}_measured_wind_speed"]), event.attributes.get(f"{start}_measured_wind_instrument")
    details = [*([instrument] if instrument else []), *([f"{fraction:.0%}"] if fraction <= 0.95 else [])]
    return f"{speed} ({', '.join(details)})" if details else speed


def _measured_cell(event: Event, starts: list[str]) -> Cell:
    return Cell(" / ".join(_measured_text(event, start) for start in starts),
                event.attributes.get(f"{starts[0]}_measured_wind_speed", -1.0))


def _measured_columns(result: SearchResult) -> list[Column]:
    if not any(name.endswith("_measured_fraction") for event in result.events for name in event.attributes):
        return []
    return [Column("Measured wind (km/s)", explained="Measured wind, reference and partner (km/s), and the part of the event measured",
                   cell=lambda search, e: _measured_cell(e, ["reference", *(f"{partner_prefix(search, p)}partner" for p in e.partners)]))]


def _alike_columns(result: SearchResult, conditions: Conditions) -> list[Column]:
    name = f"{attribute_keys(result.search, conditions).get(SAME_SOURCE.id)}_hours_passed"
    if not any(attribute.endswith(name) for event in result.events for attribute in event.attributes):
        return []

    def cell(search: Search, event: Event) -> Cell:
        starts = [partner_prefix(search, p) + name for p in event.partners]
        hours = [(event.attributes.get(start, 0), event.attributes.get(start.replace("_passed", "_failed"), 0)) for start in starts]
        return Cell(" / ".join(f"{passed} of {passed + failed} h" if passed + failed else "not known" for passed, failed in hours),
                    hours[0][0] if sum(hours[0]) else -1)
    return [Column("Winds alike", cell=cell, explained="Hours when the measured polarity, mass flux and acceleration fit a common source, "
                                                       "of the hours when enough was measured")]


def _distance_columns(result: SearchResult) -> list[Column]:
    def distances(search: Search, event: Event) -> list[float]:
        starts = ["reference", *(f"{partner_prefix(search, p)}partner" for p in event.partners)]
        return [event.attributes.get(f"{start}_distance_au", float("nan")) for start in starts]

    def cell(search: Search, event: Event) -> Cell:
        known = distances(search, event)
        return Cell(" / ".join("not known" if d != d else f"{d:.2f}" for d in known), known[0] if known[0] == known[0] else -1.0)
    known = any(name.endswith("_distance_au") for event in result.events for name in event.attributes)
    return [Column("Distances (AU)", cell=cell, explained="Distance to the Sun, reference and partner (AU)")] if known else []


def columns(result: SearchResult, conditions: Conditions) -> list[Column]:
    return [Column("Start (UTC)"), Column("Stop (UTC)"), Column("Duration"), Column("Partner"),
            *_distance_columns(result), *_condition_columns(result, conditions), *_measured_columns(result),
            *_alike_columns(result, conditions), Column("Notes")]


def _value_cell(search: Search, event: Event, attributes: tuple[str, ...]) -> Cell:
    """One value per partner; a value that changes from the start to the stop of the event shows both."""
    values = [[event.attributes[partner_prefix(search, p) + a] for a in attributes] for p in event.partners]
    return Cell(" / ".join(" to ".join(map(number, v)) for v in values), values[0][0])


def _notes(event: Event) -> list[str]:
    places = event.attributes.get("wind_measured_at", "")
    robust, agrees = _values(event, "_whole_range"), _values(event, "_measured_wind_agrees")
    return [*(["does not hold with the measured wind"] if not all(agrees) else []),
            *(text for name, text in _NOTES.items() if event.attributes[name]),
            *(["holds for any speed of the range"] if robust and all(robust) else []),
            *([f"wind measured at {places} only"] if places and agrees and "," not in places else [])]


def _values(event: Event, end: str) -> list[Any]:
    return [value for name, value in event.attributes.items() if name.endswith(end)]


def _all_hold(end: str) -> Callable[[Event], bool]:
    return lambda event: bool(_values(event, end)) and all(_values(event, end))


def _likeness(event: Event) -> str:
    """How two winds from the same source compare where they were measured."""
    if not _values(event, "_hours_passed") or not sum(_values(event, "_hours_passed") + _values(event, "_hours_failed")):
        return ""
    said = [("same polarity {} of the time", "_same_polarity_fraction", lambda v: f"{v:.0%}"),
            ("mass flux ratio {}", "_mass_flux_ratio", number), ("speed gain of {} km/s for ten times the distance", "_speed_gain_km_s", number),
            ("{} of the time in a CME", "_cme_fraction", lambda v: f"{v:.0%}")]
    known = [text.format(" and ".join(map(shown, _values(event, end)))) for text, end, shown in said if _values(event, end)]
    return f" Measured winds: {', '.join([*known, *([] if _values(event, '_cme_fraction') else ['CMEs not checked'])])}."


_PICKS: list[tuple[str, Callable[[Event], bool]]] = [
    ("Those linked by hand", lambda event: bool(_values(event, "_link")) and set(_values(event, "_link")) == {BY_HAND}),
    ("Those that hold with the measured wind", _all_hold("_measured_wind_agrees")),
    ("Those with winds alike at times", lambda event: any(_values(event, "_hours_passed"))),
    ("Those that hold for any speed of the range", _all_hold("_whole_range")),
    ("Those that are not cut", lambda event: not event.attributes["truncated"]),
    ("Those that are not a prediction", lambda event: not event.attributes["predicted"])]


def picks(events: tuple[Event, ...]) -> list[tuple[str, tuple[int, ...]]]:
    """Ways to keep only a part of the events, and which ones each keeps."""
    partners = dict.fromkeys(p for event in events for p in event.partners)
    ways = [*((f"With {p}", lambda event, p=p: p in event.partners) for p in partners), *_PICKS]
    kept = [(text, tuple(i for i, event in enumerate(events) if keeps(event))) for text, keeps in ways]
    return [(text, those) for text, those in kept if 0 < len(those) < len(events)]


def about(event: Event) -> str:
    """When it holds best, then its notes."""
    best, notes = from_epoch(best_time(event)), "; ".join(_notes(event))
    what = "The CME arrives" if seen_as_cme(event) and best == event.start else "Best match"
    return f"{what} on {best:%Y-%m-%d} at {best:%H:%M} UTC." + (f" {notes[0].upper()}{notes[1:]}." if notes else "") + _likeness(event)


def _separation(here: Place, there: Place) -> str:
    ahead, north = (there.longitude - here.longitude + 180) % 360 - 180, there.latitude - here.latitude
    return (f"{there.body} is {abs(ahead):.1f}° {'ahead' if ahead >= 0 else 'behind'} and "
            f"{abs(north):.1f}° {'north' if north >= 0 else 'south'} of {here.body}")


def separations(seen: list[Place]) -> str:
    """Of each partner from the reference, which comes first. The Sun has no direction seen from itself."""
    if not seen or not seen[0].distance:
        return ""
    apart = [_separation(seen[0], partner) for partner in seen[1:] if partner.distance]
    return f"Seen from the Sun, {'; '.join(apart)}." if apart else ""


def _foot(foot: Foot) -> str:
    latitude = round(foot.latitude)
    side = "" if latitude == 0 else " north" if latitude > 0 else " south"
    return f"{round(foot.longitude) % 360}°, latitude {abs(latitude)}°{side} ({foot.body})"


def field_lines(feet: list[Foot]) -> str:
    """Where they leave the Sun, to look for their source on a synoptic map."""
    if not feet:
        return ""
    rotations = sorted({foot.rotation for foot in feet})
    speeds = dict.fromkeys(number(foot.speed) for foot in feet)
    return (f"With a wind of {' and '.join(speeds)} km/s, field lines leave the Sun at Carrington longitude {' and '.join(map(_foot, feet))}, "
            f"in rotation{'s' if len(rotations) > 1 else ''} {' and '.join(map(str, rotations))}.")


def _row(result: SearchResult, event: Event, shown: list[Column]) -> list[Cell]:
    seconds = (event.stop - event.start).total_seconds()
    partners = ", ".join(event.partners)
    notes = "; ".join(_notes(event))
    return [Cell(f"{event.start:%Y-%m-%d %H:%M}", event.start.timestamp()),
            Cell(f"{event.stop:%Y-%m-%d %H:%M}", event.stop.timestamp()),
            Cell(duration(seconds), seconds), Cell(partners, partners),
            *(c.cell(result.search, event) if c.cell else _value_cell(result.search, event, c.attributes) for c in shown),
            Cell(notes, notes)]


def rows(result: SearchResult, conditions: Conditions) -> list[list[Cell]]:
    shown = [c for c in columns(result, conditions) if c.attributes or c.cell]
    return [_row(result, event, shown) for event in result.events]


@dataclass(frozen=True)
class Moment:
    """When a spacecraft sees an event."""
    body: str
    start: datetime
    stop: datetime


def moments(search: Search, event: Event) -> list[Moment]:
    """At the reference, then at each partner that sees it at another time."""
    here = Moment(search.reference, event.start, event.stop)
    there = [Moment(p, *(from_epoch(t) for t in partner_interval(event, partner_prefix(search, p))))
             for p in event.partners]
    return [here, *(m for m in there if (m.start, m.stop) != (here.start, here.stop))]


def as_tooltip(text: str) -> str:
    """Qt would read as HTML a text that looks like it, such as one from someone else's catalog."""
    return f"<span style='white-space:pre'>{escape(text)}</span>"


_NUMBER = r"-?[\d.]+(e[+-]?\d+)?"
_NUMBERS = re.compile(rf"{_NUMBER}(( / | to ){_NUMBER})*")


def _in_a_spreadsheet(text: str) -> str:
    """In one cell, and never run as a formula: https://owasp.org/www-community/attacks/CSV_Injection"""
    line = " ".join(text.split())
    risky = line.startswith(("=", "+", "-", "@", '"', "'"))  # quotes around a cell are removed when it is pasted
    return f"'{line}" if risky and not _NUMBERS.fullmatch(line) else line


def as_text(titles: list[str], cells: list[list[Cell]]) -> str:
    """A table that a spreadsheet can paste."""
    return "\n".join("\t".join(map(_in_a_spreadsheet, line)) for line in [titles, *([cell.text for cell in row] for row in cells)])


def search_text(search: Search, conditions: Conditions) -> str:
    known = {use.id: _in_a_sentence(conditions[use.id].label) for use in search.conditions if use.id in conditions}
    labels = ", ".join(known.get(use.id, use.id) for use in search.conditions)
    return (f"{search.reference} with {_partners_text(search)}, {search.start:%Y-%m-%d} to {search.stop:%Y-%m-%d}: {labels}{_during_text(search)}")


def summary(result: SearchResult) -> str:
    count = len(result.events)
    return "No event" if count == 0 else f"{count} event{'s' if count > 1 else ''}"


def _why_none(search: Search) -> str:
    """What is missing when each condition holds at times and yet nothing was found."""
    alone = len(search.conditions) == 1 and (search.match == "any" or len(search.partners) == 1)
    reasons = [*([] if alone else ["at the same time as the rest"]),
               *(["for long enough"] if search.min_duration or (alone and not search.during) else []),
               *([f"during an event of {_catalog_name(search)}"] if search.during else [])]
    return "but never " + " ".join(reasons)


def _closest_approach(search: Search, condition: Condition, limit: Limit, partner: str,
                      times: np.ndarray, numbers: np.ndarray) -> str:
    margins = limit.margin(numbers)
    nearest = int(np.nanargmax(margins))
    if margins[nearest] >= 0 and condition.otherwise:
        return f"{partner}: the {condition.quantity.lower()} is within the limit at times, but {condition.otherwise}"
    if margins[nearest] >= 0:
        return f"{partner}: '{condition.label}' holds at times, {_why_none(search)}"
    day = np.datetime64(int(times[nearest]), "s").astype("datetime64[D]")
    return (f"Closest to {partner}: {condition.quantity.lower()} {number(float(numbers[nearest]))} {condition.unit} on {day}, "
            f"the limit is {limit_text(limit, condition.unit)}")


def closest_approaches(result: SearchResult, conditions: Conditions) -> list[str]:
    """When nothing was found, how near each condition came to its limit."""
    if result.events:
        return []
    return [_closest_approach(result.search, conditions[use.id], use.limit or conditions[use.id].default_limit,
                              partner, *curves[use.id])
            for use in result.search.conditions for partner, curves in result.curves.items()
            if np.isfinite(curves[use.id][1]).any()]


def _left_out(result: SearchResult) -> list[str]:
    """The partners of which nothing is known over the whole period."""
    def known(partner: str) -> bool:
        return any(np.isfinite(numbers).any() for _, numbers in result.curves.get(partner, {}).values())
    return [p for p in result.search.partners if not known(p)]


def notes(result: SearchResult, conditions: Conditions) -> tuple[list[str], list[str]]:
    """What must be read to understand the result, then the rest."""
    lost = _left_out(result)
    vital = [w for w in result.warnings if any(partner in w for partner in lost)]
    return [*vital, *closest_approaches(result, conditions)], [w for w in result.warnings if w not in vital]


def explain(error: ValidationError, model: type[BaseModel]) -> str:
    """The error in the words of the form: field titles instead of names."""
    def line(e) -> str:
        message = e["msg"].removeprefix("Value error, ")
        field = model.model_fields.get(str(e["loc"][0])) if e["loc"] else None
        return f"{field.title or e['loc'][0]}: {message}" if field else message
    return "\n".join(line(e) for e in error.errors())
