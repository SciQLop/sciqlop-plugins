"""Gemini CLI backend plugin for SciQLop's generic agent chat dock.

Registers `GeminiBackend` with the shared agent registry and makes sure the
shared chat dock exists. All chat UI is owned by SciQLop core.
"""
from SciQLop.components.agents import ensure_agent_dock, register_agent_backend

from .backend import GeminiBackend


def load(main_window):
    register_agent_backend(GeminiBackend)
    return ensure_agent_dock(main_window)
