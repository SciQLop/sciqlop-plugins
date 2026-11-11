# Proposal: workspace tools, CLIs installed with uv per workspace

Revised with the SciQLop session's review (2026-11-11, against SciQLop e22dabcaf).
**Implemented in SciQLop d08978788** (`SciQLop/components/workspaces/backend/tools.py`); sciqlop_vibe 0.2.0 uses it.
Not done there yet: the update offer, removing unused tools, an npm kind.

## Why

Mistral Vibe cannot go into the workspace venv. Its wheel pins every dependency exactly:
`agent-client-protocol==0.11.0` and `mcp==2.3.0`, while SciQLop needs `>=0.12` and `<2`.
It has to live in its own environment, like `uv tool install mistral-vibe` makes.

Today each agent plugin finds its CLI on its own:
- Kimi and Vibe look it up on PATH, and the user installs it by hand.
- opencode installs itself with npm and runs its own install dialog, through the dock's
  `on_activated` hook.

A SciQLop hook would serve every plugin that needs a CLI, and SciQLop already ships uv.

## The shape

1. **Plugins declare their tools in `plugin.json`.**
   ```json
   "tools": [{"package": "mistral-vibe", "version": ">=3.1,<4",
              "commands": ["vibe-acp", "vibe"], "python": ">=3.12,<3.15"}]
   ```
   - `python` and `kind` are optional. `kind` defaults to "uv", so opencode can move later
     with an "npm" kind, without a format change.
   - `PluginDesc` parses `tools`, so it covers folder plugins and App Store wheels alike.
2. **The workspace's tools are the enabled plugins' tools.** They are computed like
   `python_dependencies`, and nothing is recorded in the manifest. So the list never goes
   stale and leaves with the plugin. Only declared tools can be installed. This is a
   consistency rule, not a security boundary, since a plugin already runs any code it likes.
3. **Install on demand, never during the workspace sync at start-up.** Nothing happens until
   a backend needs its command. A missing tool is offered again the next time it's needed.
4. **Files live in `<workspace>/.tools/`.** They go under `envs/` and `bin/`, with
   `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` pointing there.
   - uv hardlinks from its cache, so a second workspace costs little disk space.
   - Workspace archives leave `.tools` out.
   - A workspace reset keeps it.
5. **The install command** is `uv tool install --native-tls [--python …] "<package><range>"`.
   - It always passes `--python`: the launcher's Python when it fits the tool's `python`
     range, else a uv-managed one in that range (the install offer says it downloads one).
   - Never let uv pick on its own. On 2026-11-11, a plain `uv tool install mistral-vibe` on
     macOS picked Python 3.15. Vibe pins `rpds-py==0.30.0`, which has no 3.15 wheel, so uv
     built it from source, fetched Rust, and failed: PyO3 0.27 stops at 3.14.
   - It does not use `live_install`'s override and constraint files: the point is to keep the
     tool's pins out of SciQLop's stack.
6. **A small API**, in `SciQLop/components/workspaces/backend/tools.py`:
   - `declared_tools()`;
   - `tool_command(name)`: the path, or it raises `ToolMissing(package, command)`;
   - `install_tool(tool, on_line)`.
7. **The agent dock catches `ToolMissing`** when starting a session. It shows one generic
   offer, "Install Mistral Vibe (about 100 MB)?", with progress, then retries. This replaces
   each plugin's own install dialog.
8. **Updates:** when the installed version falls outside the plugin's range, the dock
   offers an update. It never updates on its own.
9. **Clashes:** two tools with the same command name in one workspace are reported as a
   plugin conflict, never forced.

A tool's sign-in and config stay in the user's home (`~/.vibe`), so they are shared across
workspaces. Only the program is per workspace.

Unused tools are kept when their plugin is disabled, because they are costly to download
again. Removing one from the workspace details can come later.

## On the plugin side (sciqlop_vibe)

- Declare `mistral-vibe` in `plugin.json`.
- `acp_command()` uses `tool_command("vibe-acp")` and lets `ToolMissing` propagate. On a
  SciQLop without the hook, it falls back to PATH.
