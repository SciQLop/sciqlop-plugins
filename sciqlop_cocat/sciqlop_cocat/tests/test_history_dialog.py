import asyncio
from datetime import datetime

import cocat_rs

from sciqlop_cocat.history import Version
from sciqlop_cocat.history_dialog import HistoryDialog

VERSIONS = [Version(2, datetime(2026, 11, 9, 15, 0), "a@x.org", "", "1 event added"),
            Version(1, datetime(2026, 11, 8, 9, 30), "b@x.org", "first draft", "2 events added")]


class FakeHistory:
    project_id, catalogue = "p", None

    def __init__(self, refuse=()):
        self.calls, self._refuse = [], set(refuse)

    async def _record(self, name, *args):
        self.calls.append((name, *args))
        if name in self._refuse:
            raise cocat_rs.Forbidden("viewers cannot restore")

    async def load(self):
        await self._record("load")
        return VERSIONS

    async def restore(self, version):
        await self._record("restore", version)

    async def name(self, version, name):
        await self._record("name", version, name)

    async def copy(self, version, name):
        await self._record("copy", version, name)
        return "new-id"


async def _settle(coroutine):
    try:
        return await coroutine
    except Exception as error:
        return error


def make(qtbot, history, on_copied=None):
    dialog = HistoryDialog(history, "Team", on_copied)
    dialog._run = lambda coroutine, then=None: dialog._finish(asyncio.run(_settle(coroutine)), then)
    qtbot.addWidget(dialog)
    dialog.refresh()
    return dialog


def test_versions_are_listed_newest_first(qtbot):
    dialog = make(qtbot, FakeHistory())
    assert dialog.rows() == [("2026-11-09 15:00", "a@x.org", "", "1 event added"),
                             ("2026-11-08 09:30", "b@x.org", "first draft", "2 events added")]


def test_restore_then_reload(qtbot):
    history = FakeHistory()
    dialog = make(qtbot, history)
    dialog.restore(VERSIONS[1])
    assert history.calls == [("load",), ("restore", 1), ("load",)]
    assert "Restored version 1" in dialog.status_text()


def test_a_refused_restore_is_shown(qtbot):
    dialog = make(qtbot, FakeHistory(refuse={"restore"}))
    dialog.restore(VERSIONS[0])
    assert dialog.status_text() == "Refused: viewers cannot restore"


def test_naming_reloads(qtbot):
    history = FakeHistory()
    dialog = make(qtbot, history)
    dialog.name(VERSIONS[0], "before cleanup")
    assert history.calls[1:] == [("name", 2, "before cleanup"), ("load",)]


def test_a_copy_is_handed_on(qtbot):
    copied = []
    dialog = make(qtbot, FakeHistory(), on_copied=lambda *a: copied.append(a))
    dialog.copy(VERSIONS[1], "trial")
    assert copied == [("new-id", "trial")]


def test_an_empty_history_says_so(qtbot):
    history = FakeHistory()

    async def nothing():
        return []
    history.load = nothing
    assert "No saved version" in make(qtbot, history).status_text()
