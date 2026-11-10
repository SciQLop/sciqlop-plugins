"""Public catalogues followed live: read-only projects the server keeps up to date."""
import pytest

from SciQLop.components.catalogs.backend.provider import NodeType
from sciqlop_cocat import questions
from sciqlop_cocat.tests.test_provider_rooms import ROOMS, FakeSession, make_provider, opened, run  # noqa: F401

DONKI = {"id": "public.donki.cme", "name": "CMEs", "folder": "DONKI", "source": "", "description": "",
         "role": "viewer", "changed": "", "count": 40,
         "relay": {"source": "NASA DONKI", "url": "https://kauai.ccmc.gsfc.nasa.gov/DONKI/",
                   "refreshed_at": "2026-11-10T20:00:00Z", "published": True}}


@pytest.fixture
def session(monkeypatch):
    from sciqlop_cocat.tests import test_provider_rooms
    monkeypatch.setattr(test_provider_rooms, "PUBLIC", [*test_provider_rooms.PUBLIC, DONKI])
    return FakeSession(rooms=ROOMS)


@pytest.fixture
def choose(monkeypatch):
    asked = []

    def answer(index):
        monkeypatch.setattr(questions, "ask_choice", lambda title, label, items: asked.append(items) or index)
    return answer, asked


def followed(make_provider, session, choose, index=1):
    answer, _ = choose
    answer(index)
    p = make_provider(session)
    run(p.connect())
    run(p.follow_public_catalogue())
    return p


def test_a_followed_public_catalogue_is_a_read_only_live_folder(make_provider, session, choose, opened):
    p = followed(make_provider, session, choose)
    assert p.folder_display_name([DONKI["id"]]) == "CMEs (public)"
    assert opened[DONKI["id"]].connected_with == ("https://h", "token")
    assert not p._can_write(DONKI["id"])
    with pytest.raises(PermissionError):
        p.create_catalog("mine", [DONKI["id"]])


def test_it_is_followed_again_at_the_next_start(make_provider, session, choose, opened):
    followed(make_provider, session, choose)
    again = make_provider(FakeSession(rooms=ROOMS))
    run(again.connect())
    assert DONKI["id"] in again._rooms and again.folder_display_name([DONKI["id"]]) == "CMEs (public)"


def test_the_choice_leaves_out_what_is_already_followed(make_provider, session, choose):
    p = followed(make_provider, session, choose)
    answer, asked = choose
    answer(None)
    run(p.follow_public_catalogue())
    assert asked[-1] == ["MMS / Bow shocks (12 events)"]


def test_unfollow_forgets_it_and_its_copy(make_provider, session, choose, tmp_path):
    p = followed(make_provider, session, choose)
    [unfollow] = [a for a in p.folder_actions([DONKI["id"]]) if a.name == "Unfollow"]
    unfollow.callback([DONKI["id"]])
    assert DONKI["id"] not in p._room_infos and DONKI["id"] not in p._rooms
    assert not list((tmp_path / "cache").glob(f"{DONKI['id']}.*"))
    again = make_provider(FakeSession(rooms=ROOMS))
    run(again.connect())
    assert DONKI["id"] not in again._room_infos


def test_a_followed_catalogue_offers_only_what_a_reader_can_do(make_provider, session, choose):
    p = followed(make_provider, session, choose)
    assert [a.name for a in p.folder_actions([DONKI["id"]])] == ["Unfollow", "History…"]


def test_its_tooltip_names_the_source_it_follows(make_provider, session, choose):
    p = followed(make_provider, session, choose)
    text = p.node_tooltip(NodeType.FOLDER, [DONKI["id"]])
    assert "Public catalogue" in text and "From NASA DONKI, refreshed 2026-11-10" in text and "read-only" in text


def test_a_list_its_source_stopped_says_so():
    from sciqlop_cocat.tips import public_tip
    stopped = {**DONKI, "relay": {**DONKI["relay"], "published": False}}
    assert "No longer published by NASA DONKI" in public_tip(stopped, state="synced", catalogues=1)
    assert "From" not in public_tip({**DONKI, "relay": None}, state="synced", catalogues=1)


def test_signed_out_shows_no_followed_catalogue(make_provider, session, choose):
    p = followed(make_provider, session, choose)
    run(p.sign_out())
    assert DONKI["id"] not in p._room_infos


def test_follow_is_offered_when_online(make_provider, session):
    p = make_provider(session)
    run(p.connect())
    assert "Follow a public catalogue…" in [a.name for a in p.actions()]
