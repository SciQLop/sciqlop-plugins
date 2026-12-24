"""The files opened last, kept from one session to the next."""
from __future__ import annotations
import json
import logging
import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths

logger = logging.getLogger(__name__)
_KEPT = 8


def store() -> Path:
    data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    return Path(data) / "sciqlop" / "cdf_workbench" / "recent.json"


def is_url(source: str) -> bool:
    return source.startswith(("http://", "https://"))


def _stored() -> list[str]:
    try:
        sources = json.loads(store().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in sources if isinstance(s, str)] if isinstance(sources, list) else []


def recent_files() -> list[str]:
    """Paths and URLs, latest first, without the files that are gone."""
    return [source for source in _stored() if is_url(source) or os.path.isfile(source)]


def remember(source: str) -> None:
    source = source if is_url(source) else os.path.abspath(source)
    sources = [source, *(s for s in _stored() if s != source)][:_KEPT]
    try:
        store().parent.mkdir(parents=True, exist_ok=True)
        store().write_text(json.dumps(sources), encoding="utf-8")
    except OSError:
        logger.warning("Can't remember the files opened last", exc_info=True)


def last_folder() -> str:
    return next((os.path.dirname(source) for source in recent_files() if not is_url(source)), "")
