"""Keep the user's Speasy cache and SciQLop settings out of the tests.

Speasy and SciQLop read these variables when they are imported, so this must run first.
"""
import os
import tempfile

for _name in ("SPEASY_CACHE_PATH", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
    os.environ[_name] = tempfile.mkdtemp(prefix="sciqlop_conjunctions_")

if os.environ.get("CONJUNCTIONS_LIVE") != "1":
    os.environ["SPEASY_SKIP_INIT_PROVIDERS"] = "1"
