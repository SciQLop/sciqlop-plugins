"""Claude backend plugin for SciQLop's generic agent chat dock.

Registers `ClaudeBackend` with the shared agent registry and makes sure the
shared chat dock exists. All chat UI (the docked panel, its toolbar button and
icon, the Tools-menu entry) is owned by SciQLop core — this plugin contributes
only a backend.
"""
import threading

from PySide6.QtCore import QTimer

from SciQLop.components.agents import ensure_agent_dock, register_agent_backend

from .backend import ClaudeBackend, fetch_models


def load(main_window):
    register_agent_backend(ClaudeBackend)
    dock = ensure_agent_dock(main_window)
    # Asking the CLI for its models takes seconds, up to 12 offline: never at SciQLop start.
    threading.Thread(target=_fetch_models_for, args=(dock,), daemon=True).start()
    return dock


def _fetch_models_for(dock) -> None:
    models = fetch_models()
    if models:
        QTimer.singleShot(0, dock, lambda: _show_models(dock, models))


def _show_models(dock, models) -> None:
    ClaudeBackend.model_choices = models
    reload = getattr(dock, "reload_backend_models", None)
    if callable(reload):
        reload()
