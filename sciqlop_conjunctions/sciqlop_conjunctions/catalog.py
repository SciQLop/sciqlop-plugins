"""Saves what a search found as a SciQLop catalog."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import ValidationError

from .model import ConjunctionError, Event, Search, SearchResult, as_utc

DEFAULT_PROVIDER = "Catalogs (cocat-rs)"
SEARCH = "conjunctions_search"
"""The attribute with the search that found an event, so that its catalog can be opened again, here or by a colleague."""
_OF_SCIQLOP = "__sciqlop_uuid__"
_CATALOGS_OFF = "SciQLop's catalogs are switched off. Switch on Shared Catalogs (sciqlop_cocat) in Settings, Plugins"


def _exists(path: str) -> bool:
    from SciQLop.user_api.catalogs import catalogs
    try:
        catalogs.get(path)
        return True
    except KeyError:
        return False


def paths() -> list[str]:
    from SciQLop.user_api.catalogs import catalogs
    return catalogs.list()


def shown(path: str) -> str:
    return " / ".join(path.split("//"))


def among(path: str, listed: list[str]) -> bool:
    """A catalog saved without a project is listed in the one SciQLop chose for it."""
    ends = [(p.split("//")[0], p.split("//")[-1]) for p in (path, *listed)]
    return ends[0] in ends[1:]


def events_of(path: str) -> list[Any]:
    """At least one. Waits for a catalog still loading, unless on the GUI thread."""
    from SciQLop.user_api.catalogs import catalogs
    try:
        events = catalogs.get(path)
    except KeyError as e:
        raise ConjunctionError(f"there is no catalog named {path!r}") from e
    except ValueError as e:
        raise ConjunctionError(f"cannot read the catalog {path!r}: {e}") from e
    if catalogs._still_loading(path):  # no public way to know that `get` stopped waiting and gave only a part
        raise ConjunctionError(f"the catalog {path!r} is still loading, try again in a moment")
    if not len(events):  # SciQLop only logs a failed download
        raise ConjunctionError(f"the catalog {path!r} has no event, or could not be loaded")
    return list(events)


def span(event: Any) -> tuple[float, float]:
    return as_utc(event.start_time).timestamp(), as_utc(event.stop_time).timestamp()


def intervals(path: str) -> list[tuple[float, float]]:
    """When the events of a catalog start and stop."""
    return [span(e) for e in events_of(path)]


def _event(saved: Any, search: Search) -> Event:
    attributes = {name: value for name, value in saved.meta.items() if name not in (SEARCH, _OF_SCIQLOP)}
    seen = str(attributes.get("partners", "")).split(", ")
    return Event(as_utc(saved.start_time), as_utc(saved.stop_time), tuple(p for p in search.partners if p in seen), attributes)


def _elsewhere(count: int) -> tuple[str, ...]:
    if not count:
        return ()
    said, them = ("1 event of this catalog comes", "it is") if count == 1 else (f"{count} events of this catalog come", "they are")
    return (f"{said} from elsewhere: {them} not shown, and replacing the catalog would remove {'it' if count == 1 else 'them'}",)


def saved_result(path: str) -> SearchResult:
    """The events of a catalog as they are now, and the search that found them. It has no curves."""
    events = events_of(path)
    asked = next((e.meta[SEARCH] for e in events if SEARCH in e.meta), None)
    if asked is None:
        raise ConjunctionError(f"the catalog {path!r} was not saved by a search of conjunctions")
    try:
        search = Search.model_validate_json(asked)
    except ValidationError as e:
        raise ConjunctionError(f"cannot read the search of {path!r}: {e}") from e
    found = [_event(e, search) for e in events if e.meta.get(SEARCH) == asked]
    ours = tuple(sorted((e for e in found if e.partners), key=lambda e: e.start))
    return SearchResult(search, ours, _elsewhere(len(events) - len(ours)), ())


def overlapping(events: tuple[Event, ...], spans: list[tuple[float, float]]) -> tuple[Event, ...]:
    return tuple(e for e in events
                 if any(start <= e.stop.timestamp() and stop >= e.start.timestamp() for start, stop in spans))


def save_result(result: SearchResult, path: Optional[str] = None, replace: bool = False) -> str:
    """Saves the events and returns the catalog's path, by default named after the search.

    Without `replace`, an existing catalog is left alone, as events may have been edited by hand since."""
    from SciQLop.user_api.catalogs import catalogs
    path = path or f"{DEFAULT_PROVIDER}//{result.search.name}"
    if not replace:
        if not result.events:
            raise ConjunctionError(f"{result.search.name!r} found nothing, so there is no catalog to save")
        if _exists(path):
            raise FileExistsError(f"there is already a catalog {path!r}: save under another path, or with "
                                  "replace=True to replace its events")
    asked = result.search.model_dump_json(fallback=str)
    try:
        catalogs.save(path, [(e.start, e.stop, {**e.attributes, SEARCH: asked}) for e in result.events])
    except KeyError as e:
        off = e.args[0].startswith(f"Provider not found: {DEFAULT_PROVIDER!r}")
        raise ConjunctionError(_CATALOGS_OFF if off else e.args[0]) from e
    return path
