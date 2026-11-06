"""SciQLop catalog provider backed by cocat-rs rooms.

Each joined room is a folder (``path[0]`` is the room id). Local edits are written to the room by
uuid; they do not come back from the room, so every edit updates the SciQLop side itself too.
Remote changes are applied by ``remote.RoomListener`` inside :meth:`remote_changes`.
"""
from __future__ import annotations

import json
from contextlib import contextmanager

from typing import Any

from PySide6.QtCore import QObject, QTimer

from SciQLop.components.catalogs import Capability, Catalog, CatalogEvent, CatalogProvider
from SciQLop.components.catalogs.backend.provider import _SENTINEL
from SciQLop.components.sciqlop_logging import getLogger
from speasy.core import make_utc_datetime

from .convert import (
    SCHEMA_ATTR_PREFIX,
    SUBPATH_ATTR,
    decode_subpath,
    encode_subpath,
    event_rows,
    schema_specs,
    split_typed_meta,
)

log = getLogger(__name__)

PROVIDER_NAME = "Shared (cocat-rs)"
RANGE_DEBOUNCE_MS = 100
CAPABILITIES = frozenset({
    Capability.EDIT_EVENTS,
    Capability.CREATE_EVENTS,
    Capability.DELETE_EVENTS,
    Capability.CREATE_CATALOGS,
    Capability.DELETE_CATALOGS,
    Capability.RENAME_CATALOG,
    Capability.MOVE_CATALOG,
})


class CocatRsEvent(CatalogEvent):
    def apply_remote_range(self, start, stop) -> None:
        start, stop = make_utc_datetime(start), make_utc_datetime(stop)
        if (start, stop) == (self._start, self._stop):
            return
        self._start, self._stop = start, stop
        self.range_changed.emit()


def _catalogue_rows(room, cocat_cat):
    try:
        arrays = cocat_cat.event_arrays(attributes=True)
        return event_rows(arrays, arrays["attributes"])
    except TypeError:  # cocat-rs 0.1.0: two reads, a remote change between them can misalign rows
        arrays = cocat_cat.event_arrays()
        try:
            return event_rows(arrays, cocat_cat.event_attributes())
        except ValueError:
            return event_rows(arrays, [room.event(u).attributes for u in arrays["uuid"]])


class CocatRsProvider(CatalogProvider):
    def __init__(self, author: str = "SciQLop", parent: QObject | None = None):
        self._author = author
        self._rooms: dict = {}                 # room id -> cocat_rs.Room
        self._catalogs: dict[str, Catalog] = {}
        # simplify: an event leaves this map only when deleted or when its room is left, even if
        # it no longer sits in any loaded catalogue; fine until rooms hold huge orphan sets.
        self._wrappers: dict[str, dict[str, CocatRsEvent]] = {}  # room id -> uuid -> event
        self._default_room_id: str | None = None
        self._remote_depth = 0
        self._pending_ranges: dict[tuple[str, str], CocatRsEvent] = {}  # (room id, uuid) -> event
        self._listen_handles: dict = {}        # room id -> cocat_rs ListenHandle
        self._status: dict[str, str] = {}      # room id -> cocat_rs room status
        super().__init__(name=PROVIDER_NAME, parent=parent,
                         description="Catalogs edited live with collaborators, through cocat-rs.")
        self._range_timer = QTimer(self)
        self._range_timer.setSingleShot(True)
        self._range_timer.setInterval(RANGE_DEBOUNCE_MS)
        self._range_timer.timeout.connect(self.flush_ranges)

    # ---- rooms ----

    def attach_room(self, room_id: str, room) -> None:
        self._rooms[room_id] = room
        self._wrappers.setdefault(room_id, {})
        for cocat_cat in room.catalogues():
            self._wrap_catalogue(room_id, cocat_cat)
        self.folder_added.emit([room_id])

    def listen_room(self, room_id: str) -> None:
        """Must run on the qasync loop: cocat-rs calls the listener back on the loop running now."""
        from .remote import RoomListener
        self._listen_handles[room_id] = self._rooms[room_id].listen(RoomListener(self, room_id))

    def detach_room(self, room_id: str):
        self.flush_ranges()
        handle = self._listen_handles.pop(room_id, None)
        if handle is not None:
            handle.close()
        for catalog in self._catalogs_of(room_id):
            self._forget_catalog(catalog)
        self._wrappers.pop(room_id, None)
        self._status.pop(room_id, None)
        return self._rooms.pop(room_id, None)

    def room_status(self, room_id: str) -> str:
        return self._status.get(room_id, "offline")

    def room_status_changed(self, room_id: str, value: str) -> None:
        self._status[room_id] = value
        self.status_changed.emit()

    @contextmanager
    def remote_changes(self):
        self._remote_depth += 1
        try:
            yield
        finally:
            self._remote_depth -= 1

    # ---- lookups and wrapping ----

    def _catalogs_of(self, room_id: str) -> list[Catalog]:
        return [c for c in self._catalogs.values() if c.path and c.path[0] == room_id]

    def _room_of(self, catalog: Catalog):
        return self._rooms.get(catalog.path[0]) if catalog.path else None

    def _cocat_catalogue(self, catalog: Catalog):
        room = self._room_of(catalog)
        if room is None:
            return None
        try:
            return room.catalogue(catalog.uuid)
        except RuntimeError:
            return None

    def _wrapper(self, room_id: str, uuid: str, start, stop, meta: dict) -> CocatRsEvent:
        wrappers = self._wrappers.setdefault(room_id, {})
        if uuid not in wrappers:
            wrappers[uuid] = CocatRsEvent(uuid=uuid, start=start, stop=stop, meta=meta, parent=self)
        return wrappers[uuid]

    def _wrap_catalogue(self, room_id: str, cocat_cat) -> Catalog:
        attributes = cocat_cat.attributes
        catalog = Catalog(uuid=cocat_cat.uuid, name=cocat_cat.name, provider=self,
                          path=[room_id, *decode_subpath(attributes.get(SUBPATH_ATTR))])
        self._catalogs[catalog.uuid] = catalog
        specs = schema_specs(attributes)
        if specs:
            self._attribute_specs[catalog.uuid] = specs
        room = self._rooms[room_id]
        self._set_events(catalog, [self._wrapper(room_id, r.uuid, r.start, r.stop, r.meta)
                                   for r in _catalogue_rows(room, cocat_cat)])
        self.catalog_added.emit(catalog)
        return catalog

    def _forget_catalog(self, catalog: Catalog) -> None:
        self._catalogs.pop(catalog.uuid, None)
        self._attribute_specs.pop(catalog.uuid, None)
        CatalogProvider.remove_catalog(self, catalog)

    def _warn_unavailable(self, action: str, catalog: Catalog) -> None:
        log.warning("Cannot %s in catalog '%s': its room is not joined", action, catalog.name)

    # ---- CatalogProvider: catalogues ----

    def catalogs(self) -> list[Catalog]:
        return list(self._catalogs.values())

    def capabilities(self, catalog: Catalog | None = None) -> set[str]:
        return set(CAPABILITIES) if self._rooms else set()

    def _room_for_new_catalog(self, path: list[str] | None) -> str:
        if path:
            if path[0] not in self._rooms:
                raise KeyError(f"Room '{path[0]}' is not joined")
            return path[0]
        if self._default_room_id in self._rooms:
            return self._default_room_id
        if not self._rooms:
            raise RuntimeError("No rooms joined")
        return next(iter(self._rooms))

    def create_catalog(self, name: str, path: list[str] | None = None) -> Catalog:
        room_id = self._room_for_new_catalog(path)
        sub_path = list(path[1:]) if path else []
        attributes = {SUBPATH_ATTR: encode_subpath(sub_path)} if sub_path else None
        cocat_cat = self._rooms[room_id].create_catalogue(name=name, author=self._author,
                                                          attributes=attributes)
        return self._wrap_catalogue(room_id, cocat_cat)

    def rename_catalog(self, catalog: Catalog, new_name: str) -> None:
        cocat_cat = self._cocat_catalogue(catalog)
        if cocat_cat is None:
            return self._warn_unavailable("rename", catalog)
        cocat_cat.name = new_name
        catalog.name = new_name
        self.catalog_renamed.emit(catalog)

    def remove_catalog(self, catalog: Catalog) -> None:
        cocat_cat = self._cocat_catalogue(catalog)
        if cocat_cat is None:
            return self._warn_unavailable("remove", catalog)
        cocat_cat.delete()
        self._forget_catalog(catalog)

    def move_catalog(self, catalog: Catalog, new_path: list[str]) -> None:
        if list(catalog.path) == list(new_path):
            return
        if not new_path or new_path[0] != catalog.path[0]:
            raise ValueError("Moving catalogs across cocat rooms is not supported")
        cocat_cat = self._cocat_catalogue(catalog)
        if cocat_cat is None:
            raise KeyError(f"Catalog {catalog.name!r} not found in room {new_path[0]!r}")
        if len(new_path) > 1:
            cocat_cat.set_attributes(**{SUBPATH_ATTR: encode_subpath(list(new_path[1:]))})
        elif SUBPATH_ATTR in cocat_cat.attributes:
            cocat_cat.remove_attributes([SUBPATH_ATTR])
        super().move_catalog(catalog, new_path)

    def _persist_attribute_spec(self, catalog: Catalog, key: str, spec) -> None:
        from SciQLop.core.knobs import spec_to_dict
        cocat_cat = self._cocat_catalogue(catalog)
        if cocat_cat is not None:
            cocat_cat.set_attributes(**{SCHEMA_ATTR_PREFIX + key: json.dumps(spec_to_dict(spec))})

    def _persist_attribute_spec_removal(self, catalog: Catalog, key: str) -> None:
        cocat_cat = self._cocat_catalogue(catalog)
        if cocat_cat is not None:
            cocat_cat.remove_attributes([SCHEMA_ATTR_PREFIX + key])

    # ---- CatalogProvider: events ----

    def _held_elsewhere(self, room_id: str, uuid: str, catalog: Catalog) -> bool:
        return any(e.uuid == uuid for c in self._catalogs_of(room_id) if c is not catalog
                   for e in self._events.get(c.uuid, []))

    def add_event(self, catalog: Catalog, event: CatalogEvent) -> None:
        room, cocat_cat = self._room_of(catalog), self._cocat_catalogue(catalog)
        if cocat_cat is None:
            return self._warn_unavailable("add an event", catalog)
        room_id = catalog.path[0]
        typed, attributes = split_typed_meta(event.meta)
        known = event.uuid in self._wrappers[room_id]
        with room.transaction():
            if not known:
                room.create_event(start=event.start, stop=event.stop, author=self._author,
                                  uuid=event.uuid, attributes=attributes or None, **typed)
            cocat_cat.add_events([event.uuid])
        self._add_event(catalog, self._wrapper(room_id, event.uuid, event.start, event.stop, attributes))

    def remove_event(self, catalog: Catalog, event: CatalogEvent) -> None:
        room, cocat_cat = self._room_of(catalog), self._cocat_catalogue(catalog)
        if cocat_cat is None:
            return self._warn_unavailable("remove an event", catalog)
        room_id = catalog.path[0]
        self._remove_event(catalog, event)
        with room.transaction():
            cocat_cat.remove_events([event.uuid])
            if not self._held_elsewhere(room_id, event.uuid, catalog):
                room.event(event.uuid).delete()
                self._wrappers[room_id].pop(event.uuid, None)
                self._pending_ranges.pop((room_id, event.uuid), None)

    def set_event_meta(self, catalog: Catalog, event: CatalogEvent, key: str, value: Any) -> None:
        room = self._room_of(catalog)
        if room is None:
            return self._warn_unavailable("edit an event", catalog)
        if event.meta.get(key, _SENTINEL) == value:
            return
        event.set_meta(key, value)
        room.event(event.uuid).set_attributes(**{key: value})
        self.event_meta_changed.emit(catalog, event, key)

    def remove_event_meta(self, catalog: Catalog, event: CatalogEvent, key: str) -> None:
        room = self._room_of(catalog)
        if room is None:
            return self._warn_unavailable("edit an event", catalog)
        if key not in event.meta:
            return
        event.remove_meta(key)
        room.event(event.uuid).remove_attributes([key])
        self.event_meta_changed.emit(catalog, event, key)

    def set_events_meta(self, catalog: Catalog, events: list[CatalogEvent], key: str, value: Any) -> None:
        room = self._room_of(catalog)
        if room is None:
            return self._warn_unavailable("edit events", catalog)
        with room.transaction():
            super().set_events_meta(catalog, events, key, value)

    def _on_event_range_changed(self, event: CatalogEvent, catalog: Catalog) -> None:
        super()._on_event_range_changed(event, catalog)
        if self._remote_depth or not catalog.path:
            return
        self._pending_ranges[(catalog.path[0], event.uuid)] = event
        self._range_timer.start()

    def flush_ranges(self) -> None:
        self._range_timer.stop()
        pending, self._pending_ranges = self._pending_ranges, {}
        for room_id in {room_id for room_id, _ in pending}:
            room = self._rooms.get(room_id)
            if room is None:
                continue
            with room.transaction():
                for (rid, uuid), event in pending.items():
                    if rid == room_id:
                        self._write_range(room, event)

    @staticmethod
    def _write_range(room, event: CatalogEvent) -> None:
        try:
            room.event(event.uuid).range = (event.start, event.stop)
        except RuntimeError:
            log.debug("Range edit of a deleted event %s dropped", event.uuid)
