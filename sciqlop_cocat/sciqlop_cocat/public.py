"""Public catalogues followed live. Each one is a project of one catalogue that every signed-in
account reads and the server keeps up to date (curators, or a relay from DONKI, AMDA, ...): following
it shows it read-only, where a copy would go stale."""
from __future__ import annotations

from pathlib import Path

import cocat_rs

from . import questions
from .sharing_dialog import describe

KEPT = ("id", "name", "folder", "description", "relay")


def public_label(public: dict) -> str:
    folder = f"{public['folder']} / " if public.get("folder") else ""
    return f"{folder}{public['name']} ({public['count']} events)"


def as_info(row: dict):
    return cocat_rs.ProjectInfo(row["id"], row["name"], "viewer")


class Following:
    """Mixed into the provider: its rooms, infos and remembered state are used as they are."""

    async def public_listing(self) -> list | None:
        try:
            public = await self._session.call(cocat_rs.raw.public_catalogues)
        except Exception as error:
            self.error_occurred.emit(f"Cannot list the public catalogues: {describe(error)}")
            return None
        if not public:
            self._tell("The server has no public catalogue yet.")
            return None
        return public

    def _followed_row(self, room_id: str) -> dict | None:
        return next((row for row in self._remembered.followed if row["id"] == room_id), None)

    async def follow_public_catalogue(self) -> None:
        public = await self.public_listing()
        if public is None:
            return
        followed = {row["id"] for row in self._remembered.followed}
        choices = [row for row in public if row["id"] not in followed]
        if not choices:
            self._tell("You already follow every public catalogue.")
            return
        chosen = questions.ask_choice("Follow a public catalogue", "Public catalogue:",
                                      [public_label(row) for row in choices])
        if chosen is not None:
            await self.follow(choices[chosen])

    async def follow(self, row: dict) -> None:
        kept = {key: row.get(key) for key in KEPT}
        self._remembered.followed = [*self._remembered.followed, kept]
        self._public_ids.add(row["id"])
        self._room_infos[row["id"]] = as_info(row)
        self.folder_added.emit([row["id"]])
        await self.join_room(row["id"])
        self.status_changed.emit()

    def unfollow(self, room_id: str) -> None:
        self.leave_room(room_id)
        self._forget_followed(room_id)
        for path in Path(self._cache_dir).glob(f"{room_id}.*"):
            path.unlink()
        self.status_changed.emit()

    def _forget_followed(self, room_id: str) -> None:
        self._remembered.followed = [row for row in self._remembered.followed if row["id"] != room_id]
        self._public_ids.discard(room_id)
        if self._room_infos.pop(room_id, None) is not None:
            self.folder_removed.emit([room_id])
