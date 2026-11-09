"""Catalogues kept on this computer only, in cocat-rs projects that never meet a server: what tscat
does, with cocat-rs's events (status, confidence, trash, smart catalogues) and its file formats.

Every edit is written to disk at once; there is no Save. History and sharing need a server, so they
are not offered here.
"""
from __future__ import annotations

import asyncio
import getpass
import uuid

import cocat_rs

from SciQLop.components.catalogs import Catalog, ProviderAction

from .provider import CocatRsProvider

FIRST_PROJECT = "Local"


class LocalProvider(CocatRsProvider):
    NAME = "Local (cocat-rs)"
    DESCRIPTION = "Catalogs kept on this computer, in cocat-rs projects."

    def __init__(self, cache_dir, parent=None):
        super().__init__(author=getpass.getuser(), session=None, cache_dir=cache_dir, parent=parent)

    def start(self) -> None:
        asyncio.ensure_future(self.connect())

    async def connect(self) -> bool:
        infos = self._remembered.projects or [self._new_info(FIRST_PROJECT, personal=True)]
        self._remembered.projects = infos
        self._default_room_id = infos[0].id
        self._room_infos = {info.id: info for info in infos}
        self._connected = True
        for room_id in self._room_infos:
            self.folder_added.emit([room_id])
            await self.join_room(room_id)
        self.status_changed.emit()
        return True

    @staticmethod
    def _new_info(name: str, personal: bool = False):
        return cocat_rs.ProjectInfo(str(uuid.uuid4()), name, "owner", personal=personal)

    async def create_project(self, name: str):
        info = self._new_info(name)
        await self.add_project(info)
        return info

    def _go_online(self, room_id: str, room) -> None:
        """Never: a local project has no server."""

    def _online(self) -> bool:
        return False

    def node_icon(self, node_type, path=None):
        return None  # SciQLop's own: no connection to show

    def actions(self, catalog: Catalog | None = None) -> list[ProviderAction]:
        if catalog is not None:
            return self._catalog_actions(catalog)
        return [ProviderAction(name="New local project…", callback=lambda _: self._ask_and_create_project())]

    def folder_actions(self, path: list[str]) -> list[ProviderAction]:
        if len(path) != 1 or path[0] not in self._room_infos:
            return []
        return self._import_actions(path[0])
