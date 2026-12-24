"""Files other programs may rewrite while they are open, and writing them without risk."""
from __future__ import annotations
import os
import shutil
from typing import Optional

import pycdfpp

Signature = tuple[int, int, int]


class FileChanged(Exception):
    pass


def signature(path: str) -> Optional[Signature]:
    """Changes when the file is written or replaced. None: there is no such file."""
    try:
        status = os.stat(path)
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size, status.st_ino


def require_unchanged(path: str, opened: Optional[Signature]) -> None:
    if signature(path) != opened:
        raise FileChanged(f"{os.path.basename(path)} changed on disk since it was opened: reload it")


def save_cdf(cdf: pycdfpp.CDF, path: str) -> None:
    """Written beside the file, then put in its place: a full disk doesn't cost the old version,
    and a program reading that version can finish."""
    target = os.path.realpath(path)
    written = f"{target}.{os.getpid()}.part"
    try:
        pycdfpp.save(cdf, written)
        if os.path.exists(target):
            shutil.copymode(target, written)
        os.replace(written, target)
    finally:
        if os.path.exists(written):
            os.remove(written)
