# SciQLop changes the cocat-rs plugin asked for

All five landed on SciQLop `main` in d41c38a31 (2026-11-10, not in a release yet). The plugin uses
each one when the running SciQLop has it, and keeps its older behaviour otherwise.

| Hook in SciQLop | What the plugin does with it | Without it (SciQLop 0.13, 0.14) |
|---|---|---|
| `node_tooltip(node_type, path, catalog)` | Tooltips on the root (who is signed in), projects (role, sync state, own project, size) and catalogues (events, author, date, rule, shape axis) | No tooltip but the root's description |
| `status_changed` repaints folder rows | Project badges and "(read-only)" refresh at once | They refresh on the next hover or scroll |
| `capabilities_changed = Signal(object)` | A role change emits it; open event tables and selections stay | Every catalogue of the project is removed and added again |
| `notice = Signal(str)` | "Server unreachable, showing the last session", "no longer have access", "catalogues moved" are information, not failures | Sent as errors |
| `ProviderAction.tooltip` | Every context-menu action explains itself (`tips.ACTIONS`) | No tooltips on actions |

## Next: a menu on each event span (proposed 2026-11-10, not started)

Goal: edit an event's attributes from the plot panel, without going through the catalog browser.

**Today.** A span reports only dragging, selection and delete (SciQLopPlots `SciQLopSpan`). The
panel's right-click menu doesn't know which event is under the cursor; plugins get only
`{"panel": name}`. The catalog browser's event table is the only attribute editor. Left-clicking a
span selects its row there, which is today's detour.

**Proposal.**
1. SciQLopPlots: a small down-chevron (▾) in the span's top corner, drawn only while the mouse is
   over the span or the span is selected (panels can show thousands of spans), and only on the top
   plot of a multi-plot span. A span too narrow to hold it gets the chevron just above it. A click on
   it, or a right-click anywhere on the span, emits a new `menu_requested(QPoint global_pos)` signal.
   A chevron rather than a wheel: it reads "a menu opens here", not "settings".
2. SciQLop: the catalog overlay connects to it and opens an event menu:
   - Edit attributes…: a small form over the event's attributes, using the catalogue's attribute
     specs when it has some, writing through `provider.set_event_meta` / `remove_event_meta`;
   - Zoom to event, Copy start and stop, Delete;
   - actions from the event's provider, through a new hook
     `event_actions(catalog, event) -> list[ProviderAction]` (default: none).
   Entries that edit are disabled when the catalogue lacks `Capability.EDIT_EVENTS` or
   `DELETE_EVENTS`.
3. This plugin: nothing needed for the first version (editing already goes through
   `set_event_meta` and follows the project's role). Later, `event_actions` could offer
   "History of this event".

Not needed after all: joining a project when its folder is expanded. The plugin joins every
project at connect.
