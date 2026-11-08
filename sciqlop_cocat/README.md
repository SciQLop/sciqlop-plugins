# sciqlop-cocat

Shared SciQLop catalogues, synced live between users, through the Rust client
[cocat-rs](https://github.com/SciQLop/cocat-rs).

It shows up in the catalog browser as **Shared (cocat-rs)**. It can run next to SciQLop's
built-in "Collaborative Catalogs" plugin (shown as **Shared**); SciQLop logs a warning when
both are enabled.

## Use

1. Settings > Plugins > Shared Catalogs (cocat-rs): set your CoCat username (email) and
   password. The server URL is an advanced setting; it defaults to the Rust server
   `https://sciqlop.lpp.polytechnique.fr/cocat-dev/`.
2. In the catalog browser, right-click **Shared (cocat-rs)** > Connect. Your projects appear;
   your own project is the default (the first one if you have none).
3. Right-click a project > Join. Its catalogues open at once from the local copy
   (`<SciQLop data dir>/data/cocat_rs/`) and sync in the background. Leave closes it.
4. Right-click a project > Open in browser shows it in the CoCat web app, where you can see
   who has access and share it. Right-click **Shared (cocat-rs)** > Open CoCat in browser
   opens the app itself.

Needs a CoCat server that speaks the cocat-rs protocol (cocat-dev does; the production
`/cocat/` server does not yet).

- Deleting an event or catalogue moves it to the project's trash; another cocat-rs client can
  restore it.
- A project where you are a viewer is read-only, and shows "(read-only)" in the tree. The
  server ignores a viewer's edits anyway.
- A SciQLop rating (1 to 10) is stored as the event's confidence (rating / 10).
- A smart catalogue (one with a rule) is read-only here: its events follow the rule and
  refresh after any edit in the project. Merged intervals it computes show up as events but are
  not stored anywhere.

## Develop

Load from source with `extra_plugins_folders` (see the repo's AGENTS.md). Tests, from the
repo root, with the SciQLop dev venv (needs `cocat-rs` installed there):

```bash
QT_QPA_PLATFORM=offscreen uv run --project ../SciQLop pytest sciqlop_cocat
```

The live test starts a throwaway local `cocat-server` (build it from cocat-rs):

```bash
COCAT_SERVER=<path to cocat-server> QT_QPA_PLATFORM=offscreen \
  uv run --project ../SciQLop pytest sciqlop_cocat -m live
```
