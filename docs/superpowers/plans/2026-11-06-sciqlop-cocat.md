# sciqlop_cocat Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new external plugin `sciqlop_cocat` that shows shared cocat catalogues in SciQLop through the new Rust client `cocat-rs`, side by side with the built-in "Collaborative Catalogs" plugin.

**Architecture:** One `CatalogProvider` subclass named "Shared (cocat-rs)". Each joined room is a `cocat_rs.Room` opened from a local cache and connected in the background. Remote changes arrive through one listener object per room. Local edits go straight to the room by uuid. Range edits are debounced by a single provider-wide timer and flushed in one room transaction.

**Tech Stack:** Python ≥3.10, PySide6, qasync, SciQLop catalog backend (`SciQLop.components.catalogs`), `cocat-rs` 0.1.x, numpy, pytest + pytest-qt.

**Spec:** `docs/superpowers/specs/2026-11-06-sciqlop-cocat-brief.md` (the brief from the cocat-rs session). Behavioural reference: SciQLop's `SciQLop/plugins/collaborative_catalogs/cocat_provider.py`.

## Global Constraints

- Provider name: **`"Shared (cocat-rs)"`**. Never `"Shared"` (drag-and-drop and panel_manager look providers up by name).
- Dependency: **`cocat-rs>=0.1,<0.2`**, plus `numpy` and `SciQLop>=0.13.1,<0.15.0`. Not `cocat`. Same list in `pyproject.toml` and `plugin.json`.
- No `wire_websocket`, `wire_file`, `httpx`, `jwt`: connection, reconnection and backoff belong to the Rust client.
- Blocking network calls (`cocat_rs.login`, `cocat_rs.rooms`) never run on the Qt thread: `asyncio.to_thread`.
- `room.listen(...)` is called from code running on the qasync loop, so listener callbacks land on the Qt main thread.
- Attribute keys kept from the old plugin: `sciqlop_path` (folder sub-path, `/`-joined) and `sciqlop_schema__<key>` (JSON of `spec_to_dict(spec)`).
- Room cache dir: `SciQLop.components.storage.user_data_dir("cocat_rs")`.
- No machine-local paths in tracked files. No push without the user's go.
- Tests run with the SciQLop dev venv: `QT_QPA_PLATFORM=offscreen uv run --project ../SciQLop pytest sciqlop_cocat` from this repo. One run at a time, in the foreground.

**Prerequisite (user's call, not the implementer's):** `cocat-rs` is not installed in the SciQLop `.venv`. Before Task 1, ask the user to run `! uv pip install --python ../SciQLop/.venv "cocat-rs>=0.1,<0.2"` (or install it their way). Tests import it for real; they do not mock it.

## Design notes (decided here, not in the spec)

- **Why a per-event Python object still exists.** SciQLop's `CatalogProvider` stores events as `CatalogEvent` QObjects. That is base-class territory, out of scope. The speed gain here: no per-event `QTimer`, no per-event observers, and the initial load is two Rust calls per catalogue (`event_arrays()` + `event_attributes()`) instead of one property read per field per event. `simplify:` lazy event wrappers need a SciQLop base change; revisit if a 100k-event catalogue is still slow to open.
- **Echo guard.** Our own edits do not come back from the room. So every local edit updates the SciQLop side itself, then writes to the room. Remote changes are applied inside `provider.remote_changes()`, a context manager that stops the range-change hook from queuing them back as local writes.
- **One wrapper per event uuid, shared across catalogues.** `provider._events_by_uuid: dict[str, CocatRsEvent]`. Remote `event_range(uuid, …)` updates that one object. `simplify:` entries leave the map only on `event_removed` or room leave; an event removed from its last catalogue but not deleted stays until then.
- **Rooms are folders.** `path[0]` is the room id (a uuid on the Rust server). `folder_display_name` returns the room's name; the owned room named "Personal" gets " (default)" and is listed first.
- **Author** of created catalogues and events: the configured username, else `"SciQLop"`.
- **Default server URL:** `https://sciqlop.lpp.polytechnique.fr/cocat-dev/` (the Rust server; production `/cocat` is still Python). Advanced setting; change the default when the Rust server goes to production.

## Open questions for the cocat-rs session (relay through the user)

1. `cat.event_arrays()` and `cat.event_attributes()` read the document in two separate transactions. A remote change landing between them can misalign rows. Could `event_attributes()` rows carry the uuid, or `event_arrays()` take an `attributes=True` flag? Until then Task 2 falls back to `room.event(uuid).attributes` when the lengths differ.
2. In `events_added(catalogue, uuids)` and friends, is `catalogue` the catalogue's uuid string? The plan assumes yes.
3. Does `room.close()` block (flushing to disk)? The plan calls it on the Qt thread at leave and shutdown.

## Review Focus

1. **Remote range change while the user is dragging the same event.** Expect: the remote value is shown, the user's pending write is not lost silently: last writer wins, and the remote apply must not be re-sent as a local edit. Test in Task 4 (`test_remote_range_is_not_echoed_back`).
2. **Session expires mid-use** (`status("unauthorized")`). Expect: one re-login, `room.set_cookie(new)`, no dialog storm; if credentials are now wrong, one error, room stays offline but usable. Test in Task 5.
3. **Server unreachable at Connect.** Expect: one `error_occurred`, provider stays disconnected, UI not frozen. Test in Task 5.
4. **Remote change for an unknown uuid** (catalogue or event not loaded, or already removed). Expect: ignored with a debug log, never an exception. Tests in Task 4.
5. **Event dropped from another provider** (meta contains `tags`, `products`, `rating`). Expect: they become cocat typed fields, other keys become attributes; nothing is lost. Test in Task 3.

---

### Task 1: Scaffold + pure conversion helpers

**Files:**
- Create: `sciqlop_cocat/pyproject.toml`, `sciqlop_cocat/README.md`
- Create: `sciqlop_cocat/sciqlop_cocat/__init__.py` (empty for now; Task 6 adds `from .plugin import load`)
- Create: `sciqlop_cocat/sciqlop_cocat/plugin.json`
- Create: `sciqlop_cocat/sciqlop_cocat/convert.py`
- Create: `sciqlop_cocat/sciqlop_cocat/tests/__init__.py`, `tests/conftest.py`, `tests/test_convert.py`

**Interfaces:**
- Produces (`convert.py`):
  - `SUBPATH_ATTR = "sciqlop_path"`, `SCHEMA_ATTR_PREFIX = "sciqlop_schema__"`
  - `encode_subpath(segments: list[str]) -> str`
  - `decode_subpath(value) -> list[str]` (accepts `None`, `""`, `"a/b"`, or a list)
  - `schema_specs(attributes: dict) -> dict[str, KnobSpec]` (user key → spec; bad JSON skipped)
  - `@dataclass(frozen=True) EventRow(uuid: str, start: datetime, stop: datetime, meta: dict)`
  - `event_rows(arrays: dict, attributes: list[dict]) -> list[EventRow]` (aware UTC datetimes)
  - `split_typed_meta(meta: dict) -> tuple[dict, dict]` → `(typed, attributes)`, typed keys are `tags`, `products`, `rating`

Packaging: copy `sciqlop_sismo/pyproject.toml` shape. Name `sciqlop-cocat`, version `0.1.0`, entry point `sciqlop_cocat = "sciqlop_cocat"`, package-data `plugin.json`, optional `test = ["pytest", "pytest-qt"]`, marker `live` skipped by default (`addopts = "-m 'not live'"`). `plugin.json`: name `"Shared Catalogs (cocat-rs)"`, `"dependencies": []`, `"disabled": false`. Conftest: copy `cdf_workbench/cdf_workbench/tests/conftest.py` (sets `SPEASY_SKIP_INIT_PROVIDERS`, `os._exit` workaround); add a `room` fixture: `cocat_rs.Room.open(tmp_path / "cache", "test-room")`, closed at teardown.

- [ ] **Step 1: Write the failing tests** in `tests/test_convert.py`:

```python
def test_subpath_roundtrip():
    assert decode_subpath(encode_subpath(["a", "b"])) == ["a", "b"]
    assert decode_subpath(None) == [] and decode_subpath("") == []
    assert decode_subpath("/a//b/") == ["a", "b"]
    assert decode_subpath(["a", "", "b"]) == ["a", "b"]

def test_schema_specs_skips_garbage_and_foreign_keys(qapp):
    good = json.dumps(spec_to_dict(<any KnobSpec from SciQLop.core.knobs>))
    specs = schema_specs({"sciqlop_schema__rating": good, "sciqlop_schema__bad": "{not json", "other": 1})
    assert list(specs) == ["rating"]

def test_event_rows_from_arrays_are_utc_aware():
    arrays = {"uuid": ["u1"], "start": np.array(["2020-01-01T00:00:00"], "datetime64[us]"),
              "stop": np.array(["2020-01-01T01:00:00"], "datetime64[us]")}
    [row] = event_rows(arrays, [{"note": "x"}])
    assert row.start == datetime(2020, 1, 1, tzinfo=timezone.utc) and row.meta == {"note": "x"}

def test_event_rows_empty_catalogue():
    assert event_rows({"uuid": [], "start": np.array([], "datetime64[us]"), "stop": np.array([], "datetime64[us]")}, []) == []

def test_split_typed_meta():
    assert split_typed_meta({"tags": ["a"], "rating": 3, "note": "n"}) == ({"tags": ["a"], "rating": 3}, {"note": "n"})
```

- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError` / `ImportError`): `QT_QPA_PLATFORM=offscreen uv run --project ../SciQLop pytest sciqlop_cocat -v`
- [ ] **Step 3: Implement `convert.py`.** Port `_encode_subpath`/`_decode_subpath`/the schema loop from the old `cocat_provider.py`. `event_rows` converts with `arr.astype("datetime64[us]").tolist()` then `.replace(tzinfo=timezone.utc)`. When `len(attributes) != len(arrays["uuid"])` it raises `ValueError` (Task 2 handles the fallback; see open question 1).
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(sciqlop_cocat): scaffold and catalogue conversion helpers` (explicit pathspecs; the tree has unrelated untracked files).

---

### Task 2: Provider: open a room, load and edit catalogues

**Files:**
- Create: `sciqlop_cocat/sciqlop_cocat/provider.py`
- Test: `sciqlop_cocat/sciqlop_cocat/tests/test_provider_catalogues.py`

**Interfaces:**
- Consumes: Task 1 helpers.
- Produces:
  - `class CocatRsEvent(CatalogEvent)` with `apply_remote_range(start, stop) -> None` (sets both, emits `range_changed` once, no-op if unchanged).
  - `class CocatRsProvider(CatalogProvider)`: `__init__(self, author: str = "SciQLop", parent=None)`, name `PROVIDER_NAME = "Shared (cocat-rs)"`.
  - `attach_room(self, room_id: str, room) -> None`: load every catalogue of an already-open `cocat_rs.Room`, emit `catalog_added`, re-emit `folder_added([room_id])`. No network.
  - `detach_room(self, room_id: str) -> object | None`: drop that room's catalogues from the tree, return the room (caller closes it).
  - `remote_changes(self)` context manager (used in Task 4; defined here because the range hook reads it).
  - Internal maps later tasks use: `_rooms: dict[str, Room]`, `_catalogs: dict[str, Catalog]`, `_events_by_uuid: dict[str, CocatRsEvent]`, `_room_of(catalog) -> Room | None`, `_wrap_catalogue(room_id, cocat_cat) -> Catalog`.
  - CatalogProvider overrides: `catalogs`, `create_catalog`, `rename_catalog`, `remove_catalog`, `move_catalog`, `capabilities`, `_persist_attribute_spec`, `_persist_attribute_spec_removal`.

Behaviour copied from the old provider: `create_catalog` with no path uses the default room (Task 5 sets `_default_room_id`; fall back to the first attached room; `RuntimeError` if none); `move_catalog` across rooms raises `ValueError`; capabilities are the same seven as the old plugin when at least one room is attached, else empty set. Loading uses `event_rows(cat.event_arrays(), cat.event_attributes())`; on `ValueError`, rebuild meta from `room.event(uuid).attributes`.

- [ ] **Step 1: Write the failing tests** (real offline `room` fixture, `qapp`):
  - `test_attach_room_loads_catalogues_with_folder_path`: create in room `cat = room.create_catalogue(name="c", author="t", attributes={"sciqlop_path": "a/b"}, events=[room.create_event(start=t0, stop=t1, author="t", attributes={"note": "x"})])`; `provider.attach_room("r", room)` → one catalog, `path == ["r", "a", "b"]`, `provider.events(c)[0].meta == {"note": "x"}`, `start == t0`.
  - `test_attach_room_loads_persisted_schema`: catalogue attribute `sciqlop_schema__rating` → `provider.attribute_spec(c, "rating")` equals the spec.
  - `test_create_catalog_writes_room_and_subpath`: `provider.create_catalog("n", ["r", "f"])` → `room.catalogue(uuid).attributes["sciqlop_path"] == "f"`, `catalog_added` emitted.
  - `test_rename_and_remove_catalog_reach_room`: rename → `room.catalogue(uuid).name == "new"`; remove → `room.catalogues()` no longer has it, `catalog_removed` emitted.
  - `test_move_catalog_updates_subpath_and_rejects_other_room`: move to `["r"]` removes `sciqlop_path`; move to `["other"]` raises `ValueError`.
  - `test_set_attribute_spec_persists_as_catalogue_attribute`.
  - `test_detach_room_clears_tree_and_capabilities`: after detach, `catalogs() == []`, `capabilities() == set()`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** `CocatRsEvent` and the provider methods above in `provider.py`.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(sciqlop_cocat): provider loads and edits catalogues of an open room`.

---

### Task 3: Provider: event edits by uuid, debounced ranges

**Files:**
- Modify: `sciqlop_cocat/sciqlop_cocat/provider.py`
- Test: `sciqlop_cocat/sciqlop_cocat/tests/test_provider_events.py`

**Interfaces:**
- Consumes: Task 2 provider.
- Produces: overrides `add_event`, `remove_event`, `set_event_meta`, `remove_event_meta`, `set_events_meta`, `_on_event_range_changed`; `flush_ranges(self) -> None` (public so tests and shutdown can force it); constant `RANGE_DEBOUNCE_MS = 100`.

Rules:
- `add_event`: `split_typed_meta(event.meta)` → `room.create_event(start, stop, author, uuid=event.uuid, attributes=…, **typed)` then `cat.add_events([uuid])`, inside one `room.transaction()`. Wrap as `CocatRsEvent`, register in `_events_by_uuid`, `_add_event`.
- `remove_event`: `_remove_event`, then `cat.remove_events([uuid])` and `room.event(uuid).delete()` in one transaction (old behaviour: removing deletes).
- `set_event_meta` / `remove_event_meta`: update `event` locally first (`event.set_meta` / `remove_meta`, since our writes don't echo), then `room.event(uuid).set_attributes(**{key: value})` / `remove_attributes([key])`, then emit `event_meta_changed`. `set_events_meta` wraps the loop in one `room.transaction()`.
- `_on_event_range_changed(event, catalog)`: call `super()`; unless inside `remote_changes()`, store `_pending_ranges[event.uuid] = (event.start, event.stop)` and (re)start one single-shot `QTimer` (`RANGE_DEBOUNCE_MS`). `flush_ranges` groups pending uuids by room and writes `room.event(uuid).range = (start, stop)` inside one `room.transaction()` per room; unknown uuids are skipped with a debug log.
- Offline/unattached room: log a warning like the old `_warn_room_unavailable`, do nothing.

- [ ] **Step 1: Write the failing tests:**
  - `test_add_event_keeps_typed_fields_and_attributes`: add `CatalogEvent(uuid=u, start, stop, meta={"tags": ["a"], "rating": 3, "note": "n"})` → `room.event(u).tags == {"a"}`, `.rating == 3`, `.attributes == {"note": "n"}`, and `u` in the catalogue's `event_arrays()["uuid"]`.
  - `test_remove_event_deletes_from_room`.
  - `test_set_event_meta_updates_wrapper_and_room`: `event.meta["k"] == 1`, `room.event(u).attributes["k"] == 1`, `event_meta_changed` emitted once.
  - `test_range_edits_are_debounced_into_one_write(qtbot)`: set `ev.start` three times; before the timer fires `room.event(u).start` is unchanged; `qtbot.waitUntil` → room has the last value.
  - `test_flush_ranges_writes_every_pending_event`: two events edited, `provider.flush_ranges()` → both updated in the room.
  - `test_range_change_inside_remote_changes_is_not_queued`: `with provider.remote_changes(): ev.apply_remote_range(a, b)` → `provider._pending_ranges == {}`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS** (Task 2 tests too).
- [ ] **Step 5: Commit** `feat(sciqlop_cocat): event edits by uuid with one debounced range writer`.

---

### Task 4: Remote changes: one listener per room

**Files:**
- Create: `sciqlop_cocat/sciqlop_cocat/remote.py`
- Test: `sciqlop_cocat/sciqlop_cocat/tests/test_remote.py`

**Interfaces:**
- Consumes: provider internals from Tasks 2–3 (`_rooms`, `_catalogs`, `_events_by_uuid`, `_wrap_catalogue`, `remote_changes()`, `_set_events`/`_add_event`/`_remove_event`, base signals).
- Produces: `class RoomListener` with `__init__(self, provider, room_id: str)` and exactly the cocat_rs listener methods: `catalogue_added(uuid)`, `catalogue_removed(uuid)`, `catalogue_renamed(uuid, name)`, `catalogue_attributes(uuid, set, removed)`, `events_added(catalogue, uuids)`, `events_removed(catalogue, uuids)`, `event_range(uuid, start, stop)`, `event_attributes(uuid, set, removed)`, `event_removed(uuid)`, `status(value)`. Plain object, not a QObject.
- Produces in provider: `attach_room` now also does `self._listen_handles[room_id] = room.listen(RoomListener(self, room_id))`; `detach_room` closes the handle. `room_status_changed(room_id, value)` hook (Task 5 fills in re-login; here it stores `_status[room_id]` and emits `status_changed`).

Each method runs inside `provider.remote_changes()` and ignores unknown uuids (debug log). Mapping:
- `catalogue_attributes`: `sciqlop_path` change → `catalog.path` + `catalog_moved`; `sciqlop_schema__*` set/removed → `_attribute_specs` + `attribute_spec_changed` (port `_handle_remote_schema_set/removed`).
- `events_added`: wrap from `room.event(uuid)` (reuse `_events_by_uuid` entry if present), inside `batch_events_update(catalog)` so a 1000-event batch emits `events_changed` once.
- `events_removed`: same batching.
- `event_attributes`: `set_meta` / `remove_meta` on the wrapper, then `event_meta_changed` for each catalog holding it.
- `event_removed`: remove from every catalogue that holds it; drop from `_events_by_uuid`.

Tests call listener methods directly on a real offline room. To fake "a remote added X", create X in the room first (our own writes don't trigger the listener), then call the method.

- [ ] **Step 1: Write the failing tests:**
  - `test_remote_catalogue_added_and_removed`.
  - `test_remote_rename_emits_catalog_renamed`.
  - `test_remote_subpath_change_moves_catalog`.
  - `test_remote_schema_set_and_removed`.
  - `test_remote_events_added_emits_events_changed_once(qtbot)`: 50 uuids → `events_changed` count 1.
  - `test_remote_event_range_updates_wrapper`.
  - `test_remote_range_is_not_echoed_back`: after `listener.event_range(u, a, b)`, `provider._pending_ranges == {}`.
  - `test_remote_event_attributes_set_and_removed`.
  - `test_remote_event_removed_leaves_every_catalogue`: same event in two catalogues.
  - `test_unknown_uuids_are_ignored`: each method with `"nope"` raises nothing, changes nothing.
  - `test_attach_room_registers_a_listener` (async, under the qasync/pytest-qt loop): `provider._listen_handles["r"]` exists; `detach_room` closes it.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement `remote.py` and the attach/detach additions.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(sciqlop_cocat): apply remote changes through one listener per room`.

---

### Task 5: Session, connect, join and leave

**Files:**
- Create: `sciqlop_cocat/sciqlop_cocat/session.py`
- Create: `sciqlop_cocat/sciqlop_cocat/settings.py`
- Modify: `sciqlop_cocat/sciqlop_cocat/provider.py`
- Test: `sciqlop_cocat/sciqlop_cocat/tests/test_session.py`, `tests/test_provider_rooms.py`

**Interfaces:**
- Produces (`settings.py`): `class CocatRsSettings(ConfigEntry)`, `category = SettingsCategory.PLUGINS`, `subcategory = "Shared Catalogs (cocat-rs)"`, `_keyring_ = KeyringMapping("server_url", "username", "password")`, fields `server_url` (default `"https://sciqlop.lpp.polytechnique.fr/cocat-dev/"`, advanced), `username`, `password` (password widget). Port from the old `settings.py`. Tests need the `XDG_CONFIG_HOME` isolation from memory `feedback_configentry_test_isolation`.
- Produces (`session.py`): `class Session` with `__init__(self, url: str, credentials: Callable[[], tuple[str, str]])`, `cookie: str | None`, `async login(self) -> bool` (`asyncio.to_thread(cocat_rs.login, …)`; `False` + log on missing credentials or any exception), `async rooms(self) -> list[RoomInfo]` (`[]` on failure). URL is stripped of a trailing `/`.
- Produces (`provider.py`): `__init__` gains `session: Session` and `cache_dir: Path`; `async connect(self) -> bool`; `disconnect(self) -> None`; `async join_room(self, room_id: str) -> None`; `leave_room(self, room_id: str) -> None`; `async close(self) -> None`; overrides `actions`, `folder_actions`, `folder_display_name`, `node_icon`; `room_status_changed` re-login.

Rules:
- `connect`: `session.login()`, then `session.rooms()`. Failure → `error_occurred.emit(...)`, stay disconnected. Success → store `RoomInfo`s, default room = owned room named `"Personal"` (first in order), `folder_added([id])` per room, `status_changed`.
- `join_room`: `cocat_rs.Room.open(cache_dir, room_id)` → `attach_room` → `room.connect(session.url, session.cookie)`. Do not wait for sync: the local copy shows at once and remote changes stream in.
- `leave_room` / `disconnect` / `close`: `flush_ranges()` first, then `detach_room`, then `room.close()`.
- `room_status_changed(room_id, "unauthorized")`: schedule one `session.login()` (guard against concurrent re-logins with an `asyncio.Lock` or an in-flight task), then `room.set_cookie(session.cookie)` on every joined room. On failure, `error_occurred` once.
- Actions: provider-level `Connect`/`Disconnect`; folder-level `Join`/`Leave` (same shape as old plugin). `node_icon(PROVIDER)`: `"link"` if any room status is `"synced"`, else `"link_off"`.

Tests monkeypatch `cocat_rs.login` / `cocat_rs.rooms` in `session.py`'s namespace (no network). The provider opens rooms through a module-level seam `open_room = cocat_rs.Room.open` in `provider.py`. Unit tests replace it with a function returning a thin wrapper around a real offline room whose `connect` and `set_cookie` only record their arguments.

- [ ] **Step 1: Write the failing tests:**
  - `test_login_runs_off_thread_and_stores_cookie`: fake `login` records `threading.current_thread()` ≠ main; `session.cookie == "c"`.
  - `test_login_without_credentials_is_false_and_does_not_call_server`.
  - `test_login_network_error_is_false`.
  - `test_connect_lists_rooms_with_personal_first`: rooms `[RoomInfo("b","Team","member"), RoomInfo("a","Personal","owner")]` → `folder_added` order `["a"], ["b"]`, `folder_display_name(["a"]) == "Personal (default)"`, `folder_display_name(["b"]) == "Team"`.
  - `test_connect_failure_emits_one_error_and_stays_disconnected`.
  - `test_join_room_opens_local_copy_and_shows_catalogues`: pre-populate a room in `cache_dir` (open, create catalogue, `save()`, close), then `join_room` shows it.
  - `test_leave_room_flushes_pending_ranges_first`.
  - `test_unauthorized_relogs_in_once_and_sets_cookie_on_rooms`: two `status("unauthorized")` calls in a row → fake `login` called once, each room's `set_cookie` got the new cookie.
  - `test_relogin_failure_emits_one_error`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement `settings.py`, `session.py`, provider additions.**
- [ ] **Step 4: Run the whole plugin suite, expect PASS.**
- [ ] **Step 5: Commit** `feat(sciqlop_cocat): log in, list rooms, join and leave through cocat-rs`.

---

### Task 6: Plugin entry point and the side-by-side warning

**Files:**
- Create: `sciqlop_cocat/sciqlop_cocat/plugin.py`
- Modify: `sciqlop_cocat/sciqlop_cocat/__init__.py` (`from .plugin import load`)
- Test: `sciqlop_cocat/sciqlop_cocat/tests/test_plugin.py`

**Interfaces:**
- Produces: `load(main_window) -> Plugin`; `class Plugin(QObject)` with `async close()` (awaits `provider.close()`); `builtin_plugin_enabled(settings: SciQLopPluginsSettings) -> bool` (true only if `settings.plugins.get("collaborative_catalogs")` exists and is enabled; the loader writes that key on first discovery).

At load: build `Session(settings.server_url, lambda: (settings.username, settings.password))`, provider with `cache_dir=user_data_dir("cocat_rs")` and `author=settings.username or "SciQLop"`. If `builtin_plugin_enabled(...)`: `log.warning("Both the built-in 'Collaborative Catalogs' plugin and 'Shared Catalogs (cocat-rs)' are enabled. They run side by side as 'Shared' and 'Shared (cocat-rs)'; disable one in Settings > Plugins if this is not intended.")`. Never refuse to start.

- [ ] **Step 1: Write the failing tests:** `builtin_plugin_enabled` for missing key / disabled / enabled; `test_load_registers_provider_by_name` (`CatalogRegistry.instance().provider_by_name("Shared (cocat-rs)")` is the plugin's provider; use `_forget_for_tests` at teardown); `test_warns_when_builtin_enabled(caplog)`; `test_close_closes_joined_rooms`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole plugin suite, expect PASS.**
- [ ] **Step 5: Commit** `feat(sciqlop_cocat): plugin entry point, warn when the built-in plugin is also on`.

---

### Task 7: Two real clients against a local cocat-server, then a manual check

**Files:**
- Create: `sciqlop_cocat/sciqlop_cocat/tests/test_live_server.py` (marked `live`)
- Modify: `sciqlop_cocat/README.md` (install, settings, dev server, how to run live tests)

The server fixture follows cocat-rs `crates/cocat-py/tests/conftest.py`: `create-user`, `create-room`, `add-user-to-room`, `serve` on a free port. The binary comes from the env var `COCAT_SERVER` (skip the module when it is unset; no hard-coded path).

- [ ] **Step 1: Write the live test** `test_two_providers_see_each_other`: two providers, two cache dirs, same room. Provider A creates a catalogue + event and edits a range; within 10 s (`qtbot.waitUntil`) provider B shows the catalogue, the event, and the new range. Then B renames the catalogue; A sees the rename.
- [ ] **Step 2: Run it**: `COCAT_SERVER=<path to cocat-server> QT_QPA_PLATFORM=offscreen uv run --project ../SciQLop pytest sciqlop_cocat -m live -v`. Expect PASS. If the user has no built server, say so and skip; don't build cocat-rs from this session.
- [ ] **Step 3: Manual check in SciQLop** (user drives, against `https://sciqlop.lpp.polytechnique.fr/cocat-dev/`): add the plugin folder to `extra_plugins_folders`, set credentials, Connect, Join "Personal", open a catalogue on a panel, drag an event edge, see the change in the web UI (`/ui/`). Edit it in the web UI, see it move in SciQLop.
- [ ] **Step 4: Full plugin suite once more**, read the real pass count and exit code.
- [ ] **Step 5: Commit** `test(sciqlop_cocat): live two-client sync test; README`. Then update project memory. Release (tag `sciqlop_cocat/v0.1.0`, AppStore entry) only when the user asks.

→ skipped: reopening previously joined rooms at startup (works offline thanks to the local cache), add when users ask for it.

## Follow-up (2026-11-07): moved to cocat-rs 0.1.1

The client now does several things this plan had the plugin do itself. Tasks 3 to 5 above describe the original design; the code differs as follows.

- Re-login: `room.connect(url, cookie, credentials)` logs in again by itself. The plugin no longer re-logs in; a status of `unauthorized` now means the client's retry failed, and is reported once.
- Initial status: `room.listen` reports the current status first, so `join_room` no longer seeds it.
- Loading: `cat.event_arrays(attributes=True)` is one aligned read; the two-read fallback is gone.
- Remote additions: read in one call with `room.event_arrays(uuids, attributes=True)`; gone events are left out.
- Removing an event: deleted only when `event.catalogues` (the room's own record) names no other catalogue, so a catalogue not yet announced to this client still keeps it.
- Unknown uuids raise `cocat_rs.NotFound`, which the plugin catches instead of `RuntimeError`.
