import os
import sys
import atexit
import tempfile

# ConfigEntry resolves its YAML folder at import time: redirect before any SciQLop import so the
# tests never read or write the developer's settings.
_sandbox = tempfile.mkdtemp(prefix="sciqlop-cocat-tests-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_sandbox, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(_sandbox, "data")
for _folder in ("config", "data"):
    os.makedirs(os.path.join(_sandbox, _folder))

# Importing SciQLop initializes Speasy's data providers, which check that each server is up.
# These tests use no data provider.
os.environ.setdefault("SPEASY_SKIP_INIT_PROVIDERS", "1")

from datetime import datetime, timedelta, timezone

import pytest
import cocat_rs

_exit_status = 0


def pytest_sessionfinish(session, exitstatus):
    global _exit_status
    _exit_status = int(exitstatus)


def _force_exit():
    """SciQLopPlots' PlotsModel singleton outlives QApplication and segfaults at interpreter
    shutdown (upstream issue). os._exit skips that, and pytest-xvfb's atexit with it, so stop
    Xvfb here and keep pytest's exit status."""
    xvfb = sys.modules.get("pytest_xvfb")
    if xvfb is not None:
        xvfb.shutdown_xvfb()
    os._exit(_exit_status)


@pytest.fixture(autouse=True, scope="session")
def _prevent_exit_segfault():
    atexit.register(_force_exit)
    yield


T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


@pytest.fixture
def room(tmp_path):
    r = cocat_rs.Project.open(tmp_path / "cache", "r")
    yield r
    r.close()


@pytest.fixture
def provider(qapp):
    from SciQLop.components.catalogs import CatalogRegistry
    from sciqlop_cocat.provider import CocatRsProvider
    p = CocatRsProvider(author="me")
    yield p
    CatalogRegistry.instance()._forget_for_tests(p)


@pytest.fixture
def attached(provider, room):
    """A provider with the offline test room attached as room id "r"."""
    provider.attach_room("r", room)
    return provider


def only(provider):
    [catalog] = provider.catalogs()
    return catalog
