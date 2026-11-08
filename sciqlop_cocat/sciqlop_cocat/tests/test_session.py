import asyncio
import threading

import cocat_rs
import pytest
from sciqlop_cocat import session as session_module
from sciqlop_cocat.session import Session


def test_login_runs_off_thread_and_stores_cookie(monkeypatch):
    seen = {}

    def login(url, user, password):
        seen.update(url=url, user=user, thread=threading.current_thread())
        return "c"

    monkeypatch.setattr(session_module.cocat_rs, "login", login)
    s = Session("https://h/cocat/", lambda: ("u", "p"))
    assert asyncio.run(s.login()) is True
    assert s.cookie == "c"
    assert seen["url"] == "https://h/cocat" and seen["user"] == "u"
    assert seen["thread"] is not threading.main_thread()


def test_login_without_credentials_is_false_and_does_not_call_server(monkeypatch):
    def login(*_):
        raise AssertionError("must not be called")

    monkeypatch.setattr(session_module.cocat_rs, "login", login)
    assert asyncio.run(Session("https://h", lambda: ("", "")).login()) is False


def test_login_network_error_is_false(monkeypatch):
    def login(*_):
        raise ValueError("connection refused")

    monkeypatch.setattr(session_module.cocat_rs, "login", login)
    s = Session("https://h", lambda: ("u", "p"))
    assert asyncio.run(s.login()) is False and s.cookie is None


def test_projects_failure_is_none(monkeypatch):
    def projects(*_):
        raise cocat_rs.Unauthorized("401")

    monkeypatch.setattr(session_module.cocat_rs, "projects", projects)
    assert asyncio.run(Session("https://h", lambda: ("u", "p")).projects()) is None


def test_credentials_are_read_fresh_and_none_when_incomplete():
    values = [("u", "p"), ("u", "")]
    session = Session("https://h/", lambda: values.pop(0))
    assert session.credentials() == ("u", "p")
    assert session.credentials() is None


def test_call_logs_in_again_once_when_the_session_expired(monkeypatch):
    monkeypatch.setattr(session_module.cocat_rs, "login", lambda url, user, password: "fresh")
    cookies = []

    def server_call(url, cookie, project_id):
        cookies.append(cookie)
        if cookie == "stale":
            raise cocat_rs.Unauthorized("expired")
        return f"{project_id} ok"

    session = Session("https://h", lambda: ("u", "p"))
    session.cookie = "stale"
    assert asyncio.run(session.call(server_call, "p1")) == "p1 ok"
    assert cookies == ["stale", "fresh"]


def test_call_lets_other_refusals_through(monkeypatch):
    def server_call(url, cookie):
        raise cocat_rs.Forbidden("no")

    with pytest.raises(cocat_rs.Forbidden):
        asyncio.run(Session("https://h", lambda: ("u", "p")).call(server_call))
