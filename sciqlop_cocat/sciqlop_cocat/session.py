"""Logging in and listing projects. cocat-rs does blocking HTTP, so it runs off the Qt thread."""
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

    def credentials(self) -> tuple[str, str] | None:
        """Read fresh each time, so a changed password is picked up without restarting."""
        user, password = self._credentials()
        return (user, password) if user and password else None

    async def login(self) -> bool:
        credentials = self.credentials()
        if credentials is None:
            log.info("No CoCat credentials configured for %s", self.url)
            return False
        user, password = credentials
        try:
            self.cookie = await asyncio.to_thread(cocat_rs.login, self.url, user, password)
        except Exception as error:
            log.error("Cannot log in to CoCat at %s: %s", self.url, error)
            return False
        return True

    async def projects(self) -> list | None:
        try:
            return await asyncio.to_thread(cocat_rs.projects, self.url, self.cookie)
        except Exception as error:
            log.error("Cannot list CoCat projects at %s: %s", self.url, error)
            return None
