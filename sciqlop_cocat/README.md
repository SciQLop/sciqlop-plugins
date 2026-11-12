# sciqlop-cocat

SciQLop catalogues, kept on your computer or with your CoCat account, and shared projects
synced live between users, through the Rust client [cocat-rs](https://github.com/SciQLop/cocat-rs).

It shows up in the catalog browser as **Catalogs (cocat-rs)**. It can run next to SciQLop's
built-in "Collaborative Catalogs" plugin (shown as **Shared**); SciQLop logs a warning when both
are enabled.

## My catalogues

- Before you ever sign in, **Catalogs (cocat-rs)** holds one project, **My catalogues**, kept on
  your computer only. It replaces tscat: every edit is on disk at once (there is no Save).
- At your first sign-in, SciQLop asks once whether to move those catalogues into your account's
  own project, also called My catalogues. Moving keeps every catalogue, event and folder, and
  removes the copy on your computer. They then follow you to other computers, and nobody else
  sees them. Not now keeps them, shown as "My catalogues (on this computer)"; right-click it >
  Move into My catalogues does it later.
- Your account's My catalogues cannot be shared: copy catalogues into another project to share
  them.
- Right-click a catalogue of another project > Link into My catalogues bookmarks it: it shows
  under My catalogues > Linked as "<name> (from <project>)", with the same events, read-only
  (edit it in its own project). Right-click the link > Unlink removes only the link. A link to a
  project you left or are no longer in stays, empty, and its tooltip says why. Links go into My
  catalogues only; the server refuses them elsewhere.
- Signed out, SciQLop keeps showing the last account's My catalogues from its local copy. Edits
  made then are sent at the next sign-in to that account. Another account gets its own.

## Shared projects

1. In the catalog browser, right-click **Catalogs (cocat-rs)** > Sign in…. Your browser opens
   the CoCat page; check that it shows the code SciQLop shows, and press Allow. Your
   projects appear, already joined. Your own project is the default (the first one if you
   have none).
2. The sign-in is kept in the system keyring: the next time SciQLop starts, it connects by
   itself. Sign out ends it. The CoCat account page lists it as "SciQLop on <your machine>",
   with Revoke. The server URL is an advanced setting (Settings > Plugins > Shared Catalogs
   (cocat-rs)); it defaults to the Rust server `https://sciqlop.lpp.polytechnique.fr/cocat-dev/`.
3. Each project's folder icon has a badge: green when synced, amber while connecting or
   offline, red when it stopped, grey when you left it. Right-click a project > Leave hides
   it, and Join brings it back; SciQLop remembers which you left.
4. If the server cannot be reached, your projects from the last session open from their local
   copies (`<SciQLop data dir>/data/cocat_rs/`). Your changes are sent once the server is back.
   Right-click **Catalogs (cocat-rs)** > Reconnect tries again at once.
5. Right-click a project > Save version… names a point in its history. History… (on a
   project, or on a catalogue for its own changes) lists who changed what and when, and
   restores, names, or copies a version as a new project.
6. Right-click a project > Sharing… shows who has access: members and their roles, and the
   groups it is shared with. If the server lets you share it, the same window changes roles,
   removes members, invites someone by email or makes an invitation link, and revokes pending
   invitations. Refusals show the server's reason. Editors can share too, unless the owner
   unticks "Editors can share this project too" there.
7. Right-click **Catalogs (cocat-rs)** > New project… creates a project you own.
8. **Public catalogues** lists every public catalogue of the server, read-only, grouped by their
   folder. Selecting one downloads it the first time (a big list, like LASCO's 43,000 events,
   takes a moment), then keeps it up to date, also at the next starts. Some follow an outside list
   (DONKI, CDAW, AMDA, ICMECAT, STIX, CACTus): their tooltip says where from and when it was
   refreshed, and they change when the source does. Drag one onto a project you can edit to copy
   it there, or onto **Catalogs (cocat-rs)** to copy it into a new project (right-click > Copy
   into a project… does the same). Unfollow stops updating it and deletes the copy on this
   computer.
9. To make one of your catalogues public, drag it onto **Public catalogues** (or right-click it >
   Submit as a public catalogue…). A form asks for its title, folder, description and a note to
   the curators. The curators review it; once they accept, a copy of it as it was when submitted
   is listed for everyone, and yours stays as it is.
10. Open in browser (on a project, or on **Catalogs (cocat-rs)** for the app itself) opens the
   CoCat web app, which also manages groups.

## Import and export

- Right-click a catalogue > Export… writes it as VOTable, tscat JSON or TFCat. TFCat draws
  every event as an area: when some events have no shape, it asks for the band to draw them
  over.
- Right-click a project you can edit > Import… reads the same formats. Import tscat
  catalogues reads your local tscat database once; it keeps the uuids, so doing it again
  updates the same catalogues.

## Notes

Needs a CoCat server that speaks the cocat-rs protocol (cocat-dev does; the production
`/cocat/` server does not yet).

- Deleting an event or catalogue moves it to the project's trash; another cocat-rs client can
  restore it.
- A project where you are a viewer is read-only, and shows "(read-only)" in the tree. The
  server ignores a viewer's edits anyway. When an owner changes your role, the project
  follows at once; when they remove you, it leaves the tree.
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

The SciQLop hooks the plugin uses when present (tooltips, notices, permission changes) are
listed in [SCIQLOP_CHANGES.md](SCIQLOP_CHANGES.md).
