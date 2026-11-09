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

Not needed after all: joining a project when its folder is expanded. The plugin joins every
project at connect.
