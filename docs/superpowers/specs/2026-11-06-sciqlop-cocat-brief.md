# Brief: a new `sciqlop_cocat` plugin in the sciqlop-plugins bundle

From the cocat-rs session, on the user's request. Decisions below were taken with the user;
the plan and the implementation are yours (follow this repo's AGENTS.md and the user's rules:
plan first, TDD, no machine-local paths in tracked files, no push without the user's go).

## What and why

cocat (shared catalogues of time-interval events, synced live between users) now has a Rust
server and a Rust client with a Python package, **`cocat-rs` 0.1.0 on PyPI**
(`pip install cocat-rs`, `import cocat_rs`, abi3 wheels for Python >= 3.10 on Linux x86_64 and
aarch64, macOS, Windows; sources: github.com/SciQLop/cocat-rs, `crates/cocat-py`).

SciQLop's built-in plugin `SciQLop/plugins/collaborative_catalogs/` (client.py, room.py,
cocat_provider.py) uses the old Python `cocat` (pycrdt). It stays as it is. The new client goes
into a **separate, external plugin `sciqlop_cocat` in this bundle**, opt-in, released on the
bundle's own schedule. Old and new SciQLop users coexist against the same server.

## Decisions already taken

1. **Distinct provider name.** SciQLop's catalog registry accepts two providers with the same
   name, but drag-and-drop (catalog_mime.py, event_mime.py) and panel_manager.py look providers
   up *by name*: two "Shared" providers would silently mix up. The new provider uses
   **"Shared (cocat-rs)"** (or similar); it takes the plain "Shared" only once it replaces the
   built-in plugin.
2. **Not exclusive, but warned.** plugin.json has no conflicts field. At startup, if the
   built-in "Collaborative Catalogs" plugin is also enabled (it is disabled by default), log a
   clear warning that both are active; do not refuse to start (side by side is harmless with
   distinct names and useful for comparison).
3. **Dependency:** `cocat-rs>=0.1,<0.2` in the plugin's python_dependencies. Not `cocat`.
4. **Use the speed features the client was built for SciQLop** (the old plugin's hot spot was a
   QObject + QTimer + ~4 observers per event):
   - one listener object per room (`room.listen(provider_or_adapter)`), no per-event observers;
   - catalogue display from `cat.event_arrays()` (uuid list + numpy datetime64[us] start/stop),
     attributes from `cat.event_attributes()` when needed;
   - edits by uuid: `room.event(uuid).range = (start, stop)`, `set_attributes(...)`.
   Keep the SciQLop-facing behaviour of the old plugin (catalog tree, sciqlop_path attribute for
   folders, `sciqlop_schema__*` attribute specs, debounced range edits, join/leave room actions).
5. **Connection is owned by the Rust client:** no wire_websocket / wire_file. Login with
   `cocat_rs.login(url, user, password) -> cookie`, rooms with `cocat_rs.rooms(url, cookie)`,
   then `Room.open(cache_dir, room_id)` (local copy, works offline, opens instantly) and
   `room.connect(url, cookie)`. Reconnection with backoff is inside the client; react to
   `status("unauthorized")` by re-logging in and calling `room.set_cookie(cookie)`.

## The cocat_rs Python surface (0.1.0)

```python
import cocat_rs as cc
cookie = cc.login(url, username, password)          # url includes any proxy prefix
infos = cc.rooms(url, cookie)                       # RoomInfo(id, name, role)
room = cc.Room.open(cache_dir, room_id)             # cache_dir is a directory, one file per room
room.connect(url, cookie); await room.synced()      # or room.wait_synced(timeout)
room.status   # "offline" | "connecting" | "synced" | "unauthorized"
room.catalogues(); room.catalogue(uuid_or_name); room.event(uuid)
room.create_catalogue(name=, author=, uuid=None, tags=None, attributes=None, events=None)
room.create_event(start=, stop=, author=, uuid=None, tags=None, products=None, rating=None, attributes=None)
with room.transaction(): ...                        # many edits -> one update for the others
cat.uuid, cat.name (settable), cat.attributes, cat.events, cat.add_events, cat.remove_events,
cat.delete(), cat.set_attributes(**kw), cat.remove_attributes(keys),
cat.event_arrays() -> {"uuid": [...], "start": ndarray, "stop": ndarray}, cat.event_attributes(keys=None)
ev.uuid, ev.start, ev.stop, ev.range (settable), ev.attributes, ev.set_attributes, ev.remove_attributes, ev.delete()
handle = room.listen(listener); handle.close(); room.close()
```
Times are timezone-aware UTC datetimes; naive input is taken as UTC.

Listener: any object; the room calls the methods it has, on the asyncio loop running when
`listen` was called (qasync = the Qt main thread), for **remote changes only** (your own edits
do not come back): `catalogue_added(uuid)`, `catalogue_removed(uuid)`,
`catalogue_renamed(uuid, name)`, `catalogue_attributes(uuid, set, removed)`,
`events_added(catalogue, uuids)`, `events_removed(catalogue, uuids)`,
`event_range(uuid, start, stop)`, `event_attributes(uuid, set, removed)`, `event_removed(uuid)`,
`status(value)`, and `changes_done()` once per batch (one remote transaction = one batch; same
kind changes merged). A raising method is logged and the rest of the batch still runs.

## Where to test

- A dev Rust server: https://sciqlop.lpp.polytechnique.fr/cocat-dev (web UI under /ui/, API docs
  /docs). Accounts were imported from the production Python server; the user can sign in with
  theirs. Production (Python) stays at /cocat.
- The old plugin's code in the SciQLop repo is the behavioural reference.
- In cocat-rs, `crates/cocat-py/tests/` shows how to run a local `cocat-server` for tests
  (CLI seeding: `cocat-server create-user`, `create-room`, `add-user-to-room`, `serve`).

## Reply

Write your plan in this repo the usual way, then tell the user it is ready for review. The
cocat-rs session can answer questions about the client and server; ask the user to relay.
