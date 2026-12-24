import netrc
import os
import stat
import sys

import pytest

from sciqlop_msa import credentials
from sciqlop_msa.credentials import MSA_HOST, read_login, save_credentials, set_entry

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def parsed(path):
    return netrc.netrc(str(path)).authenticators(MSA_HOST)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def test_netrc_path_is_the_one_python_netrc_reads(home):
    assert credentials.netrc_path() == home / ".netrc"


@posix_only
def test_new_file_is_created_private(home):
    save_credentials("alice", "s3cret")
    assert parsed(home / ".netrc") == ("alice", "", "s3cret")
    assert mode(home / ".netrc") == 0o600


def test_other_hosts_and_comments_are_kept(home):
    original = "# my machines\nmachine example.org login bob password hunter2 # bob's box\n#end\n"
    (home / ".netrc").write_text(original)
    save_credentials("alice", "s3cret")
    text = (home / ".netrc").read_text()
    assert text.startswith(original)
    assert netrc.netrc(str(home / ".netrc")).authenticators("example.org") == ("bob", "", "hunter2")
    assert parsed(home / ".netrc") == ("alice", "", "s3cret")


def test_existing_entry_is_updated_in_place():
    before = ("machine a.org login x password y\n"
              f"machine {MSA_HOST}\n  login old # keep me\n  password oldpw\n"
              "machine b.org login z password w\n")
    after = set_entry(before, MSA_HOST, "alice", "s3cret")
    assert after == before.replace("login old", "login alice").replace("oldpw", "s3cret")


def test_user_is_an_alias_of_login():
    after = set_entry(f"machine {MSA_HOST} user old password p\n", MSA_HOST, "alice", "s3cret")
    assert after == f"machine {MSA_HOST} user alice password s3cret\n"


def test_missing_password_is_added():
    after = set_entry(f"machine {MSA_HOST} login old\n", MSA_HOST, "alice", "s3cret")
    assert read_login(after, MSA_HOST) == "alice"
    assert "password s3cret" in after


def test_every_duplicate_entry_is_updated(tmp_path):
    before = f"machine {MSA_HOST} login a password b\nmachine {MSA_HOST} login c password d\n"
    path = tmp_path / "n"
    path.write_text(set_entry(before, MSA_HOST, "alice", "s3cret"))
    assert parsed(path) == ("alice", "", "s3cret")
    assert path.read_text().count("alice") == 2


def test_new_entry_goes_before_default():
    after = set_entry("machine a.org login x password y\ndefault login anon password anon\n",
                      MSA_HOST, "alice", "s3cret")
    assert after.index(MSA_HOST) < after.index("default")


def test_host_name_as_a_value_is_not_an_entry():
    before = f"machine a.org login {MSA_HOST} password y\n"
    after = set_entry(before, MSA_HOST, "alice", "s3cret")
    assert after.startswith(before)
    assert read_login(after, MSA_HOST) == "alice"


def test_macdef_body_is_not_parsed():
    before = f"machine a.org login x password y\nmacdef init\nmachine {MSA_HOST} login fake\n\n"
    after = set_entry(before, MSA_HOST, "alice", "s3cret")
    assert after.startswith(before)


@pytest.mark.parametrize("password", ['with space', 'quo"te', 'back\\slash', '#hash'])
def test_awkward_passwords_round_trip(tmp_path, password):
    path = tmp_path / "n"
    path.write_text(set_entry("", MSA_HOST, "alice", password))
    assert parsed(path) == ("alice", "", password)


def test_line_breaks_are_refused():
    with pytest.raises(ValueError):
        set_entry("", MSA_HOST, "alice", "a\nb")


@posix_only
def test_too_open_file_is_narrowed(home):
    (home / ".netrc").write_text("machine a.org login x password y\n")
    os.chmod(home / ".netrc", 0o644)
    save_credentials("alice", "s3cret")
    assert mode(home / ".netrc") == 0o600


@posix_only
def test_stricter_mode_is_not_widened(home):
    (home / ".netrc").write_text("")
    os.chmod(home / ".netrc", 0o400)
    save_credentials("alice", "s3cret")
    assert mode(home / ".netrc") == 0o400


@posix_only
def test_symlink_is_followed(home):
    target = home / "dotfiles" / "netrc"
    target.parent.mkdir()
    target.write_text("")
    os.chmod(target, 0o600)
    (home / ".netrc").symlink_to(target)
    save_credentials("alice", "s3cret")
    assert (home / ".netrc").is_symlink()
    assert parsed(target) == ("alice", "", "s3cret")


def test_status_names_login_never_password(home):
    assert "No login" in credentials.status_text()
    save_credentials("alice", "s3cret")
    status = credentials.status_text()
    assert "alice" in status and "s3cret" not in status


@posix_only
def test_status_warns_about_open_file(home):
    save_credentials("alice", "s3cret")
    os.chmod(home / ".netrc", 0o644)
    assert "others" in credentials.status_text()


def test_speasy_sees_new_login_without_restart(home, monkeypatch):
    from speasy.core import http
    monkeypatch.setattr(credentials, "_republish_products", lambda: None)
    http._auth.cache_clear()
    assert http._auth(MSA_HOST) == {}
    save_credentials("alice", "s3cret")
    credentials.apply_to_speasy()
    assert "authorization" in http._auth(MSA_HOST)
    http._auth.cache_clear()


def test_refused_listings_of_the_host_are_forgotten(monkeypatch):
    from speasy.core import any_files
    from speasy.core.cache import CacheItem, _cache
    from speasy.core.cache._function_cache import make_key_from_args

    monkeypatch.setattr(credentials, "_republish_products", lambda: None)
    prefix = "__internal__/CacheCall/speasy.core.any_files/_list_remote_files/"
    ours = prefix + make_key_from_args(f"https://{MSA_HOST}/data/Bepi/msa/l1/2025/01/")
    other = prefix + make_key_from_args("https://example.org/data/")
    for key in (ours, other):
        _cache.set(key, CacheItem([], version=1))
    credentials.apply_to_speasy()
    assert _cache.get(ours, None) is None
    assert _cache.get(other, None) is not None
    _cache.drop(other)
    assert any_files._list_remote_files  # the cached function the prefix names


def test_inventory_uses_the_credentials_host():
    from pathlib import Path
    inventory = (Path(credentials.__file__).parent / "inventory.yaml").read_text()
    assert f"https://{MSA_HOST}/" in inventory


@pytest.mark.parametrize("status", [200, 401])
def test_check_login_reports_server_status(monkeypatch, status):
    calls = []

    class Pool:
        def request(self, method, url, headers, **kwargs):
            calls.append((method, url, headers))
            return type("R", (), {"status": status})()

    monkeypatch.setattr(credentials, "_pool", lambda: Pool())
    assert credentials.check_login("alice", "s3cret") == status
    method, url, headers = calls[0]
    assert method == "HEAD" and MSA_HOST in url and "authorization" in headers


def test_login_problem_tells_what_to_do_about_a_missing_or_refused_login(tmp_path, monkeypatch):
    path = tmp_path / ".netrc"
    monkeypatch.setattr(credentials, "netrc_path", lambda: path)
    assert "No login" in credentials.login_problem()

    path.write_text(f"machine {credentials.MSA_HOST} login a password b\n")
    path.chmod(0o600)
    assert credentials.login_problem() is None

    path.write_text("default login a password b\n")
    assert credentials.login_problem() is None
