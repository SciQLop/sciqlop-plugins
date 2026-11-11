"""Antigravity CLI backend plugin for SciQLop's generic agent chat dock.

Registers `AntigravityBackend` with the shared agent registry and makes sure the
shared chat dock exists. All chat UI is owned by SciQLop core.
"""
from SciQLop.components.agents import ensure_agent_dock, register_agent_backend

from .backend import AntigravityBackend, fetch_models


def load(main_window):
    AntigravityBackend.model_choices = fetch_models()
    register_agent_backend(AntigravityBackend)
    return ensure_agent_dock(main_window)
