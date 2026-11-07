"""Pure conversions between cocat-rs room data and what SciQLop's catalog backend needs."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

SUBPATH_ATTR = "sciqlop_path"
SCHEMA_ATTR_PREFIX = "sciqlop_schema__"
TYPED_EVENT_FIELDS = ("tags", "products", "rating")


def encode_subpath(segments: list[str]) -> str:
    return "/".join(segments)


def decode_subpath(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [s for s in value.split("/") if s]
    return [str(s) for s in value if s]


def parse_schema(value):
    """One `sciqlop_schema__*` attribute value -> KnobSpec, or None when unreadable."""
    from SciQLop.core.knobs import spec_from_dict
    try:
        return spec_from_dict(json.loads(value) if isinstance(value, str) else value)
    except (TypeError, ValueError, KeyError):
        return None


def schema_key(attribute: str) -> str | None:
    if attribute.startswith(SCHEMA_ATTR_PREFIX):
        return attribute[len(SCHEMA_ATTR_PREFIX):]
    return None


def schema_specs(attributes: dict) -> dict:
    specs = {}
    for attribute, value in attributes.items():
        key = schema_key(attribute)
        spec = parse_schema(value) if key is not None else None
        if spec is not None:
            specs[key] = spec
    return specs


@dataclass(frozen=True)
class EventRow:
    uuid: str
    start: datetime
    stop: datetime
    meta: dict


def _utc(times) -> list[datetime]:
    return [t.replace(tzinfo=timezone.utc) for t in times.astype("datetime64[us]").tolist()]


def event_rows(arrays: dict, attributes: list[dict]) -> list[EventRow]:
    uuids = list(arrays["uuid"])
    if len(attributes) != len(uuids):
        raise ValueError(f"{len(attributes)} attribute rows for {len(uuids)} events")
    return [EventRow(u, start, stop, dict(meta))
            for u, start, stop, meta in zip(uuids, _utc(arrays["start"]), _utc(arrays["stop"]),
                                            attributes)]


def split_typed_meta(meta: dict[str, Any]) -> tuple[dict, dict]:
    typed = {k: v for k, v in meta.items() if k in TYPED_EVENT_FIELDS}
    rest = {k: v for k, v in meta.items() if k not in TYPED_EVENT_FIELDS}
    return typed, rest


def rows_of(arrays: dict) -> list[EventRow]:
    """Rows from cocat-rs ``event_arrays(..., attributes=True)``: one read, already aligned."""
    return event_rows(arrays, arrays["attributes"])
