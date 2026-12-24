"""The MSA data server login, kept where Speasy reads it: the user's netrc file.

Speasy asks Python's `netrc` module, which reads `~/.netrc` on every OS (on Windows
`%USERPROFILE%\\.netrc`); it ignores `_netrc` and the NETRC variable.
"""
import base64
import logging
import netrc
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MSA_HOST = "sciqlop.lpp.polytechnique.fr"
MSA_URL = f"https://{MSA_HOST}/data/Bepi/msa/"

_TOKEN = re.compile(r'"(?:\\.|[^"\\\n])*"|\S+')
_ENTRY_KEYS = ("machine", "default", "macdef")
_LOGIN_KEYS = ("login", "user")
_LISTING_CACHE_PREFIX = "__internal__/CacheCall/speasy.core.any_files/_list_remote_files/"


@dataclass(frozen=True)
class _Field:
    key: str
    value: str
    start: int
    end: int


def netrc_path() -> Path:
    return Path(os.path.expanduser("~")) / ".netrc"


def _unquote(token: str) -> str:
    if token.startswith('"'):
        return re.sub(r"\\(.)", r"\1", token[1:-1])
    return token


def _quote(value: str) -> str:
    if value and not value.startswith("#") and not re.search(r'[\s"\\]', value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _fields(text: str):
    """Keyword/value pairs as Python's netrc reads them, skipping comments and macro bodies."""
    key, in_macro, offset = None, False, 0
    for line in text.splitlines(keepends=True):
        line_start, offset = offset, offset + len(line)
        if in_macro:
            in_macro = bool(line.strip())
            continue
        for match in _TOKEN.finditer(line):
            token, start, end = match.group(), line_start + match.start(), line_start + match.end()
            if key is None and token.startswith("#"):
                break
            if key is None and token == "default":
                yield _Field("default", "", start, start)
            elif key is None:
                key = token
            else:
                yield _Field(key, _unquote(token), start, end)
                in_macro, key = key == "macdef", None
                if in_macro:
                    break


def _entries(text: str) -> list[list[_Field]]:
    entries = []
    for field in _fields(text):
        if field.key in _ENTRY_KEYS or not entries:
            entries.append([])
        entries[-1].append(field)
    return entries


def _host_entries(text: str, host: str) -> list[list[_Field]]:
    return [e for e in _entries(text) if e[0].key == "machine" and e[0].value == host]


def _entry_edits(entry: list[_Field], login: str, password: str) -> list[tuple[int, int, str]]:
    edits, missing = [], ""
    for keys, value in ((_LOGIN_KEYS, login), (("password",), password)):
        found = [f for f in entry if f.key in keys]
        edits += [(f.start, f.end, _quote(value)) for f in found]
        if not found:
            missing += f" {keys[0]} {_quote(value)}"
    if missing:
        edits.append((entry[0].end, entry[0].end, missing))
    return edits


def _apply_edits(text: str, edits) -> str:
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _new_entry(text: str, host: str, login: str, password: str) -> str:
    block = f"machine {host}\n  login {_quote(login)}\n  password {_quote(password)}\n"
    defaults = [e[0] for e in _entries(text) if e[0].key == "default"]
    if defaults:  # other netrc readers (curl) stop at `default`
        return _apply_edits(text, [(defaults[0].start, defaults[0].start, block)])
    separator = "" if not text or text.endswith("\n") else "\n"
    return text + separator + block


def set_entry(text: str, host: str, login: str, password: str) -> str:
    """`text` with `host`'s login and password set; every other byte is left alone."""
    if re.search(r"[\r\n]", login + password):
        raise ValueError("login and password cannot contain line breaks")
    ours = _host_entries(text, host)
    if not ours:
        return _new_entry(text, host, login, password)
    return _apply_edits(text, [edit for entry in ours for edit in _entry_edits(entry, login, password)])


def read_login(text: str, host: str) -> str | None:
    logins = [f.value for entry in _host_entries(text, host) for f in entry if f.key in _LOGIN_KEYS]
    return logins[-1] if logins else None  # Python's netrc keeps the last entry


def _read(path: Path) -> str:
    if not path.exists():
        return ""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _private_mode(path: Path) -> int:
    # Speasy refuses a netrc readable by group or others; keep only the owner's bits.
    return stat.S_IMODE(path.stat().st_mode) & 0o700 if path.exists() else 0o600


def _write_private(path: Path, text: str, mode: int) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".netrc.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def save_credentials(login: str, password: str) -> Path:
    path = netrc_path().resolve()  # follow a dotfiles symlink instead of replacing it
    _write_private(path, set_entry(_read(path), MSA_HOST, login, password), _private_mode(path))
    return path


def _readable_by_others(path: Path) -> bool:
    return os.name == "posix" and bool(path.stat().st_mode & 0o077)


def saved_login() -> str | None:
    return read_login(_read(netrc_path()), MSA_HOST)


def _speasy_has_a_login(path: Path) -> bool:
    try:
        return netrc.netrc(str(path)).authenticators(MSA_HOST) is not None
    except (OSError, netrc.NetrcParseError):
        return False


def login_problem() -> str | None:
    """Why Speasy would ask the MSA server without a login, None when it has one."""
    path = netrc_path()
    if _speasy_has_a_login(path) and not _readable_by_others(path):
        return None
    if saved_login() is None:
        return f"No login is saved for the MSA data server ({MSA_HOST})."
    return f"Your MSA login is ignored because other users can read {path}. Saving it again fixes that."


def status_text() -> str:
    path = netrc_path()
    login = saved_login()
    if login is None:
        return f"No login saved for {MSA_HOST}."
    text = f"Saved login: {login} (in {path})."
    if _readable_by_others(path):
        text += " Warning: the file is readable by others, so Speasy ignores it. Saving again fixes it."
    return text


def _pool():
    import urllib3
    return urllib3.PoolManager()


def check_login(login: str, password: str) -> int:
    """HTTP status of the MSA folder for this login: 200 is good, 401 is refused. HEAD: nothing is downloaded."""
    import urllib3
    headers = urllib3.make_headers(basic_auth=f"{login}:{password}")
    return _pool().request("HEAD", MSA_URL, headers=headers, timeout=10, retries=False, redirect=False).status


def _listing_cache_pattern() -> re.Pattern:
    # Speasy keys a cached listing by base64(url); a base64 prefix is only stable over whole 3-byte groups.
    url_start = f"https://{MSA_HOST}/".encode()
    stable = url_start[: len(url_start) - len(url_start) % 3]
    return re.compile("^" + re.escape(_LISTING_CACHE_PREFIX + base64.b64encode(stable).decode()))


def _republish_products():
    from .plugin import rebuild_speasy_inventory
    rebuild_speasy_inventory()


def apply_to_speasy() -> None:
    """Make Speasy use the saved login now, not after a restart."""
    from speasy.core import http
    from speasy.core.cache import drop_matching_entries

    # Speasy caches each host's netrc lookup for the whole session, even a failed one.
    http._auth.cache_clear()
    # A folder listing refused with 401 is cached as empty for 12 hours.
    drop_matching_entries(_listing_cache_pattern())
    _republish_products()
