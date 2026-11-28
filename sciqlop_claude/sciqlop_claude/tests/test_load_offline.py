"""Plugin load must not wait on the CLI: asking it for the models takes up to 12 s offline."""
import threading
import time
from unittest.mock import MagicMock

import pytest

from SciQLop.components.agents import backend as _agents_backend

pytestmark = pytest.mark.skipif(isinstance(_agents_backend, MagicMock), reason="SciQLop is stubbed in this environment")


def test_load_returns_at_once_and_the_models_come_later(monkeypatch):
    import sciqlop_claude
    from PySide6.QtCore import QCoreApplication, QObject
    release = threading.Event()
    monkeypatch.setattr(sciqlop_claude, "fetch_models", lambda: (release.wait(10), [("Opus", "opus")])[1])
    monkeypatch.setattr(sciqlop_claude, "register_agent_backend", MagicMock())
    dock = QObject()
    dock.reload_backend_models = MagicMock()
    monkeypatch.setattr(sciqlop_claude, "ensure_agent_dock", lambda window: dock)
    monkeypatch.setattr(sciqlop_claude.ClaudeBackend, "model_choices", [("Default (Claude Code)", None)])

    t0 = time.monotonic()
    assert sciqlop_claude.load(MagicMock()) is dock
    assert time.monotonic() - t0 < 1.0
    release.set()
    end = time.monotonic() + 5
    while not dock.reload_backend_models.called and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert sciqlop_claude.ClaudeBackend.model_choices == [("Opus", "opus")]
    dock.reload_backend_models.assert_called_once()
