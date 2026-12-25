"""Isolate Speasy's disk cache per run and stub SciQLop so registration
never pulls Qt global state into the test process."""
import os
import sys
import tempfile
from unittest.mock import MagicMock

# Must precede any speasy import: the cache singleton reads SPEASY_CACHE_PATH at import time.
os.environ.setdefault("SPEASY_CACHE_PATH", tempfile.mkdtemp(prefix="sciqlop_pyspedas_cache_"))

import pytest

import SciQLop.core.knobs.introspection  # noqa: F401  (the real one: knobs are read off the callbacks)
import SciQLop.user_api.knobs  # noqa: F401

for _name in ("SciQLop.user_api.virtual_products",
              "SciQLop.components.plotting.backend.easy_provider",
              "SciQLop.core.plot_hints"):
    sys.modules.setdefault(_name, MagicMock())


@pytest.fixture(autouse=True)
def _isolate_caches():
    import re

    from speasy.core.cache import drop_matching_entries

    drop_matching_entries(re.compile(".*"))
    yield
