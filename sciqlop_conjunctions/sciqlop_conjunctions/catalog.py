"""Saves what a search found as a SciQLop catalog."""
from __future__ import annotations

from typing import Optional

from .model import ConjunctionError, Event, SearchResult, as_utc

DEFAULT_PROVIDER = "Catalogs (cocat-rs)"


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


def intervals(path: str) -> list[tuple[float, float]]:
    """When the events of a catalog start and stop. Waits for a catalog still loading, unless on the GUI thread."""
    from SciQLop.user_api.catalogs import catalogs
    try:
        events = catalogs.get(path)
    except KeyError as e:
        raise ConjunctionError(f"there is no catalog named {path!r}") from e
    return [(as_utc(e.start_time).timestamp(), as_utc(e.stop_time).timestamp()) for e in events]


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
    catalogs.save(path, [(e.start, e.stop, dict(e.attributes)) for e in result.events])
    return path
