"""What the tree's tooltips say about projects, catalogues and context-menu actions."""
from __future__ import annotations

from html import escape

STATES = {
    "synced": "Synced with the server",
    "connecting": "Connecting…",
    "offline": "Offline: your changes are sent once the server is back",
    "unauthorized": "The sign-in ended: sign in again",
    "no_access": "You no longer have access",
}

ACTIONS = {
    "Sign in…": "Sign in through your browser: your catalogues follow you, and you see projects shared with you",
    "Sign out": "Stop syncing; My catalogues stays usable from this computer",
    "Connect": "Load your projects from the server",
    "Reconnect": "Try the server again now",
    "New project…": "A project of yours, which you can share",
    "Open CoCat in browser": "The CoCat web app, which also manages groups",
    "Leave": "Hide this project here; Join brings it back",
    "Join": "Load this project and keep it in sync",
    "Save version…": "Name this point of the project's history, to restore or copy it later",
    "History…": "Who changed what and when; restore, name or copy a version",
    "Sharing…": "Who has access, with which role; invite people",
    "Import…": "Add catalogues from a VOTable, tscat JSON or TFCat file",
    "Import tscat catalogues": "Copy your tscat catalogues here; doing it again updates the same ones",
    "Open in browser": "This project in the CoCat web app",
    "Export…": "Write this catalogue as VOTable, tscat JSON or TFCat",
    "Copy into a project…": "Copy this public catalogue into a project of yours, where you can edit it; or drag it onto a project",
    "Submit as a public catalogue…": "Offer a copy of it to the server's curators, to list under Public "
                                     "catalogues; or drag it onto Public catalogues",
    "Link into My catalogues": "Bookmark this catalogue in My catalogues > Linked; it stays in its own project",
    "Unlink": "Remove this link; the catalogue stays in its own project",
    "Unfollow": "Stop keeping this public catalogue up to date, and delete its copy on this computer; "
                "it stays listed",
}


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _html(title: str, rows: list[tuple[str, str]], notes: list[str]) -> str:
    """Qt shows a tooltip as rich text when it starts with a tag."""
    table = "".join(f"<tr><td style='color:gray;padding-right:8px'>{label}</td><td>{value}</td></tr>"
                    for label, value in rows)
    hints = "".join(f"<br><i>{note}</i>" for note in notes)
    return f"<b>{escape(title)}</b><table style='margin-top:4px'>{table}</table>{hints}"


def _contents(catalogues: int, smart: int, linked: int, events: int) -> str:
    kinds = [f"{smart} smart"] * bool(smart) + [f"{linked} linked"] * bool(linked)
    detail = f" ({', '.join(kinds)})" if kinds else ""
    return f"{_plural(catalogues, 'catalogue')}{detail}, {_plural(events, 'event')}"


def project_tip(info, *, state: str | None, local: bool, default: bool, catalogues: int,
                smart: int = 0, linked: int = 0, events: int = 0) -> str:
    """`state` is the sync state, or None when the project is not joined."""
    rows, notes = [], []
    if local:
        rows.append(("Stored", "on this computer only"))
    else:
        can_edit = info.role in ("owner", "editor")
        rows.append(("Role", f"{info.role}, {'you can edit it' if can_edit else 'read-only'}"))
        rows.append(("Sync", escape(STATES.get(state, state)) if state else "not loaded"))
        rows.append(("Sharing", "your own project: only you see it" if info.personal else
                     "editors can invite people" if info.editors_can_share else "owners invite people"))
    if state or local:
        rows.append(("Contains", _contents(catalogues, smart, linked, events)))
    else:
        notes.append("Right-click > Join to load it")
    if default:
        notes.append("New catalogues go here unless you choose a project")
    return _html(info.name, rows, notes)


def catalogue_tip(cocat_cat, events: int) -> str:
    lines = [_plural(events, "event")]
    if cocat_cat.author:
        lines.append(f"By {cocat_cat.author}")
    if cocat_cat.created:
        lines.append(f"Created {cocat_cat.created:%Y-%m-%d}")
    if cocat_cat.rule is not None:
        lines.append("Smart catalogue: its events follow a rule, so they cannot be edited")
    if cocat_cat.shape_axis:
        quantity, unit = cocat_cat.shape_axis
        lines.append(f"Shapes along {quantity} ({unit})")
    return "\n".join(lines)


def provider_tip(description: str, signed_in_as: str | None, offline: bool) -> str:
    if signed_in_as is None:
        account = "Not signed in: right-click > Sign in…"
    else:
        account = f"Signed in as {signed_in_as}" + (" (server unreachable)" if offline else "")
    return f"{description}\n{account}"


PUBLIC_FOLDER = ("The server's public catalogues, read-only and kept up to date. Select one to load it, "
                 "drag one onto a project to copy it there, or drag one of yours here to submit it.")


def public_tip(row: dict, *, state: str | None, events: int) -> str:
    """A listed public catalogue; `row` is the server's listing of it, `state` None until it is loaded."""
    lines = ["Public catalogue: read-only, kept up to date by the server"]
    relay = row.get("relay")
    if relay:
        lines.append(f"From {relay['source']}, refreshed {str(relay.get('refreshed_at') or '')[:10]}"
                     if relay.get("published", True) else f"No longer published by {relay['source']}")
    if row.get("description"):
        lines.append(row["description"])
    if state:
        lines += [STATES.get(state, state), _plural(events, "event")]
    else:
        lines.append("Not loaded: select it to load it"
                     + (f" ({_plural(row['count'], 'event')})" if row.get("count") is not None else ""))
    return "\n".join(lines)
