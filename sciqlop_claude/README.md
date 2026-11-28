# sciqlop-claude

Embedded Claude chat dock for SciQLop.

Uses the [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk/overview),
which spawns the `claude` CLI as a subprocess. Credentials come from your
Claude account's sign-in — **no API key required**.

## Requirements

- A Claude account with a Pro, Max, Team or Enterprise plan.
- Nothing else to install: `claude-agent-sdk`, one of this plugin's
  dependencies, carries its own copy of the `claude` CLI. The plugin uses a
  `claude` you installed yourself first, if there is one.

## Signing in

When the chat opens without a sign-in, SciQLop shows a **Sign in to Claude**
window. Press *Sign in*: the browser opens the Claude sign-in page. If the page
shows a code, paste it in the window. The window closes by itself once you are
signed in. A reply refused for the sign-in ("Not logged in") offers it again.

From a terminal instead, with a `claude` on your PATH:

```bash
claude auth login
```

The sign-in is kept in `~/.claude`, shared with every Claude Code on the machine.

## Install

Inside a SciQLop workspace:

```bash
uv pip install -e /path/to/plugins_sciqlop/sciqlop_claude
```

Or via the SciQLop app store once this plugin is bundled in the registry.

## Usage

`Tools → Claude Chat` opens the dock (or use the toolbar toggle). The plugin
exposes three read-only tools to the model by default:

- `sciqlop_window_state` — high-level snapshot of the main window
- `sciqlop_list_panels` — all open plot panels with time ranges
- `sciqlop_active_panel` — the currently active panel's products + time range

Flip **Allow write actions** in the dock header to unlock write tools
(`sciqlop_set_time_range` for now). Writes stay off by default.

## Development notes

- `agent.py` runs on the qasync event loop; don't wrap it in a `QThread`.
- All tool handlers use `@on_main_thread` from `SciQLop.user_api.threading`.
- Conversation state lives on the dock widget. Closing the dock keeps the
  session; "New session" resets it explicitly.
