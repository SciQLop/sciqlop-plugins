"""Tests must not write in the files of the person who runs them."""
import os
import pwd
from pathlib import Path


def test_the_default_folders_are_not_those_of_the_user():
    from sciqlop_radio.settings import RadioSettings

    real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)

    assert RadioSettings().cache_dir != real_home / ".cache" / "sciqlop_radio"
