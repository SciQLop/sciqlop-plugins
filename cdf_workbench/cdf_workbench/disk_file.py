"""Files other programs may rewrite while they are open, and writing them without risk."""
from __future__ import annotations
import os
import stat
import tempfile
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


def _usual_mode() -> int:
    umask = os.umask(0o077)
    os.umask(umask)
    return 0o666 & ~umask


def _take_access_of(target: str, written: str) -> None:
    """Same group and permissions as the file replaced. If its group can't be kept, no group gets access."""
    if not os.path.exists(target):
        os.chmod(written, _usual_mode())
        return
    replaced = os.stat(target)
    mode = stat.S_IMODE(replaced.st_mode)
    try:
        os.chown(written, -1, replaced.st_gid)
    except (OSError, AttributeError):  # not a member of that group, or Windows
        mode &= ~0o070
    os.chmod(written, mode)


def save_cdf(cdf: pycdfpp.CDF, path: str) -> None:
    """Written beside the file, then put in its place: a full disk doesn't cost the old version,
    and a program reading that version can finish."""
    target = os.path.realpath(path)
    descriptor, written = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".", suffix=".part")
    os.close(descriptor)
    try:
        pycdfpp.save(cdf, written)
        _take_access_of(target, written)
        os.replace(written, target)
    finally:
        if os.path.exists(written):
            os.remove(written)
