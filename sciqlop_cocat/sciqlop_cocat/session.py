"""Logging in and listing rooms. cocat-rs does blocking HTTP, so it runs off the Qt thread."""
from __future__ import annotations

import asyncio
from typing import Callable

import cocat_rs

from SciQLop.components.sciqlop_logging import getLogger

log = getLogger(__name__)


class Session:
    def __init__(self, url: str, credentials: Callable[[], tuple[str, str]]):
        self.url = url.rstrip("/")
        self._credentials = credentials
        self.cookie: str | None = None

    async def login(self) -> bool:
        user, password = self._credentials()
        if not user or not password:
            log.info("No CoCat credentials configured for %s", self.url)
            return False
        try:
            self.cookie = await asyncio.to_thread(cocat_rs.login, self.url, user, password)
        except Exception as error:
            log.error("Cannot log in to CoCat at %s: %s", self.url, error)
            return False
        return True

    async def rooms(self) -> list | None:
        try:
            return await asyncio.to_thread(cocat_rs.rooms, self.url, self.cookie)
        except Exception as error:
            log.error("Cannot list CoCat rooms at %s: %s", self.url, error)
            return None
