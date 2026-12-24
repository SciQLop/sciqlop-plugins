"""The last searches and the catalogs saved, kept from one SciQLop session to the next."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from .model import Search

log = logging.getLogger(__name__)

KEPT = 15


class Remembered(BaseModel):
    """What the panel asked for."""
    model_config = ConfigDict(frozen=True)
    search: Search
    measured_wind: bool = False


Kind = TypeVar("Kind")


class _Last(Generic[Kind]):
    """The last things of a kind, in a file."""
    kind: Any
    what: str

    def __init__(self, path: Optional[Path] = None):
        self._path = path
        self._all: list[Kind] = self._read() if path is not None else []

    def all(self) -> list[Kind]:
        """The last one first."""
        return list(self._all)

    def remember(self, thing: Kind) -> None:
        self._all = [thing, *(t for t in self._all if t != thing)][:KEPT]
        if self._path is not None:
            self._write()

    def _read(self) -> list[Kind]:
        try:
            entries = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            log.warning("could not read the %s in %s: %s", self.what, self._path, e)
            return []
        return [r for r in map(self._parsed, entries if isinstance(entries, list) else []) if r is not None]

    def _parsed(self, entry: Any) -> Optional[Kind]:
        try:
            return TypeAdapter(self.kind).validate_python(entry)
        except ValidationError as e:
            log.warning("one of the %s was dropped: %s", self.what, e)
            return None

    def _write(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            partial = self._path.with_suffix(".partial")
            entries = [TypeAdapter(self.kind).dump_python(t, mode="json") for t in self._all]
            partial.write_text(json.dumps(entries, indent=1), encoding="utf-8")
            partial.replace(self._path)
        except (OSError, TypeError, ValueError) as e:
            log.warning("could not save the %s in %s: %s", self.what, self._path, e)


class History(_Last[Remembered]):
    kind, what = Remembered, "recent searches"


class SavedCatalogs(_Last[str]):
    """Their paths."""
    kind, what = str, "saved catalogs"
