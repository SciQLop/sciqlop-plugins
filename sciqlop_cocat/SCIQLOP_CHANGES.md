# SciQLop changes the cocat-rs plugin needs

The plugin does everything it can without touching SciQLop. These are the parts that
need a change in SciQLop's catalog browser. Each one is small. Most important first.

All line numbers are from SciQLop `main` on 2026-11-09.

## 1. Tooltips on every node

**Today.** The tree asks the provider for a tooltip only on the provider row. It uses
`provider.description` (`components/catalogs/ui/catalog_tree.py:491`). Projects, folders and
catalogues have no tooltip.

**Change.** Add a hook next to `node_icon` and `folder_display_name`:

```python
def node_tooltip(self, node_type: NodeType, path: list[str] | None = None,
                 catalog: Catalog | None = None) -> str | None:
    return None
```

`CatalogTreeModel.data` calls it for `ToolTipRole` on every node. If it returns `None`, the tree
keeps today's behaviour.

**What the plugin would show.**
- Project: your role, its sync state ("synced", "connecting", "offline: changes wait"),
  whether it is your default, and how many catalogues it holds.
- Catalogue: number of events, author, creation date, the rule of a smart catalogue,
  and the shape axis (for example "frequency, kHz").
- Not-joined project: "Right-click > Join to load it".

## 2. Repaint project rows when the provider's state changes

**Today.** When a provider emits `status_changed`, only the provider row is repainted
(`catalog_tree.py:343`). The plugin's project rows show a status badge and "(read-only)", and
those don't refresh. They update only when the tree repaints for another reason, such as hover
or scroll.

**Change.** Either of these works:
- in `_on_provider_status_changed`, also emit `dataChanged` for the provider's explicit
  folder rows, with `DisplayRole` and `DecorationRole`;
- or add a `folder_changed = Signal(list)` (the path) that a provider emits for one folder.

The first needs no plugin change. The second is more precise.

## 3. A signal for changed capabilities

**Today.** SciQLop reads `capabilities()` only when a catalogue appears, when the event
table loads, and when overlays are created. When an owner demotes you to viewer, the plugin
must forget every catalogue of the project and add them again, so views notice they became
read-only. This closes open event tables and loses the selection.

**Change.** Add `capabilities_changed = Signal(object)` (a catalogue, or `None` for all of
the provider's). The event table, overlays and tree re-read capabilities when it fires. The
plugin then emits it instead of re-adding catalogues (`provider.py`, `_rewrap_room` in the
role-change path).

## 4. A channel for information that is not an error

**Today.** A provider can only emit `error_occurred`. The plugin uses it for messages that
aren't errors:
- "the server cannot be reached: showing your projects from the last session";
- "you no longer have access to project X".

It would also confirm what today passes silently, such as "3 catalogues moved into My catalogues"
after the first sign-in.

Both are shown as errors.

**Change.** Add `notice = Signal(str)`, shown like `provider_error` but as information. For
example, a status-bar message instead of an error box.

## 5. Tooltips on context-menu actions (small)

`ProviderAction` has `name`, `callback` and `icon`. The context menu already calls
`setToolTipsVisible(True)` (`catalog_browser.py`), but an action can't carry a tooltip.

**Change.** Add `tooltip: str | None = None` to `ProviderAction`, and `a.setToolTip(...)`
where menus are built. The plugin would explain, for example, "Save version…" (a named
point you can restore) and "Copy a public catalogue…".

## Not needed after all

- **Joining a project when its folder is expanded.** The plugin now joins every project at
  connect, which makes this unnecessary. If projects ever become too many to join, the hook
  would be `folder_expanded(path)`. Today an unjoined project has no children, so the tree
  wouldn't even draw an expand arrow; it would also need a placeholder child.
