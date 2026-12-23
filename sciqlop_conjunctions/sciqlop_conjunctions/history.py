"""The last searches, kept from one SciQLop session to the next."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, ValidationError

from .model import Search

log = logging.getLogger(__name__)

KEPT = 15


class Remembered(BaseModel):
    """What the panel asked for."""
    model_config = ConfigDict(frozen=True)
    search: Search
    measured_wind: bool = False


def _read(path: Path) -> list[Remembered]:
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        log.warning("could not read the recent searches in %s: %s", path, e)
        return []
    return [r for r in map(_parsed, entries if isinstance(entries, list) else []) if r is not None]


def _parsed(entry: Any) -> Optional[Remembered]:
    try:
        return Remembered.model_validate(entry)
    except ValidationError as e:
        log.warning("one recent search was dropped: %s", e)
        return None


class History:
    def __init__(self, path: Optional[Path] = None):
        self._path = path
        self._all = _read(path) if path is not None else []

    def all(self) -> list[Remembered]:
        """The last one first."""
        return list(self._all)

    def remember(self, asked: Remembered) -> None:
        self._all = [asked, *(r for r in self._all if r != asked)][:KEPT]
        if self._path is not None:
            self._write()

    def _write(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            partial = self._path.with_suffix(".partial")
            partial.write_text(json.dumps([r.model_dump(mode="json") for r in self._all], indent=1), encoding="utf-8")
            partial.replace(self._path)
        except (OSError, TypeError, ValueError) as e:
            log.warning("could not save the recent searches in %s: %s", self._path, e)
