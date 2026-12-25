"""Keep the user's Speasy cache and SciQLop settings out of the tests.

Speasy and SciQLop read these variables when they are imported, so this must run first.
"""
import os
import tempfile

import pytest

for _name in ("SPEASY_CACHE_PATH", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
    os.environ[_name] = tempfile.mkdtemp(prefix="sciqlop_conjunctions_")

if os.environ.get("CONJUNCTIONS_LIVE") != "1":
    os.environ["SPEASY_SKIP_INIT_PROVIDERS"] = "1"


@pytest.fixture(scope="session")
def qapp_cls():
    """For every file: the first one to need an application creates it for all the others."""
    from SciQLop.core.sciqlop_application import SciQLopApp
    return SciQLopApp
