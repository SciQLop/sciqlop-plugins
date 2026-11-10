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

**Proposal** (revised with the SciQLop session's review, /tmp/span-menu-comments.md).
1. One menu. A right-click over a span opens the panel's usual right-click menu, with an event
   section at the top: "Event: <label or start>", the event entries, a separator, then the panel's
   entries. SciQLop finds the span under the cursor (a hit-test from SciQLopPlots, or from the
   spans' ranges and the time axis); it should work on any plot of a multi-plot span. The Menu key
   (or Shift+F10) on a selected span opens the same menu.
2. SciQLopPlots: a small down-chevron (▾) in the span's top corner, drawn only while the mouse is
   over the span or the span is selected (panels can show thousands of spans), on the top plot
   only; just above the span when it is too narrow. Clicking it emits a new
   `menu_requested(QPoint global_pos)` signal, the only new signal needed, and opens the same menu.
   A chevron rather than a wheel: it reads "a menu opens here", not "settings".
3. The event entries:
   - Edit attributes… (in the first version: Alexis wants editing from the plot): a small
     popup next to the span, one row per attribute, built from `EventTableDelegate`
     (`createEditor` / `setModelData`) and the catalogue's attribute specs, so it edits exactly
     like the event table and cannot drift from it. Writes go through `provider.set_event_meta` /
     `remove_event_meta`. Read-only (editors disabled) without `EDIT_EVENTS`. Adding an attribute
     can wait; the table does it (`add_attribute_dialog.py`);
   - Show in catalog browser: the existing `CatalogBrowser.highlight_event(event, catalog)`;
   - Zoom to event, padded 10 % each side so the edges stay visible and draggable;
   - Copy start and stop, ISO 8601 UTC, tab-separated (two spreadsheet cells);
   - Delete, through the existing `CatalogOverlay._on_span_delete_requested` (already checks
     read-only and `DELETE_EVENTS`);
   - plugin entries: no new provider hook. The span menu calls
     `add_menu_entries(menu, CATALOG_EVENTS, context)` with the same context as the event table
     (`{"provider", "catalog", "events"}`), so a plugin entry shows in both.
4. This plugin: nothing needed for the first version. Later, "History of this event" as a
   command plus a `MenuEntry(location=CATALOG_EVENTS)`.

Not needed after all: joining a project when its folder is expanded. The plugin joins every
project at connect.
