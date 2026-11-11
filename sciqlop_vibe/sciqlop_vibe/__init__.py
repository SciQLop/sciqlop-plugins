"""Mistral Vibe backend plugin for SciQLop's generic agent chat dock.

Registers `VibeBackend` with the shared agent registry and makes sure the
shared chat dock exists. All chat UI is owned by SciQLop core: this plugin
contributes only a backend.
"""
from SciQLop.components.agents import ensure_agent_dock, register_agent_backend

from .backend import VibeBackend, fetch_models


def load(main_window):
    VibeBackend.model_choices = fetch_models()
    register_agent_backend(VibeBackend)
    return ensure_agent_dock(main_window)
