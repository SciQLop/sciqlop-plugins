import asyncio
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("SciQLop")

from sciqlop_conjunctions import catalog
from sciqlop_conjunctions.model import ConjunctionError, Event, Search, SearchResult

START = datetime(2024, 6, 14, 4, 39, 43, 456000, tzinfo=timezone.utc)
ATTRIBUTES = {"search": "JUICE alignments", "reference": "JUICE", "partners": "Solar Orbiter, Earth", "truncated": False,
              "predicted": True, "radial_alignment_closest": 0.25,
              "radial_alignment_closest_time": "2024-06-16T23:16:00Z", "same_plasma_wind_speed": 400.0,
              "partner_start": "2024-06-12T00:43:00.456000Z"}


def result(*attributes):
    search = Search(name="JUICE alignments", reference="JUICE", partners=["Earth"], start="2024-01-01",
                    stop="2025-01-01", conditions=[{"id": "sciqlop_conjunctions.radial_alignment"}])
    events = tuple(Event(START + timedelta(days=10 * i), START + timedelta(days=10 * i + 5), ("Earth",), a)
                   for i, a in enumerate(attributes))
    return SearchResult(search, events, (), ())


@pytest.fixture(scope="session")
def qapp_cls():
    from SciQLop.core.sciqlop_application import SciQLopApp
    return SciQLopApp


@pytest.fixture
def provider(qapp):
    from SciQLop.components.catalogs.backend.dummy_provider import DummyProvider
    from SciQLop.components.catalogs.backend.registry import CatalogRegistry
    p = DummyProvider(num_catalogs=0, name="In memory")
    yield p
    CatalogRegistry.instance().unregister(p)


def read(path):
    from SciQLop.user_api.catalogs import catalogs
    events = list(catalogs.get(path))
    for event in events:
        event.meta.pop("__sciqlop_uuid__")
        event.meta.pop(catalog.SEARCH, None)
    return events


def test_saved_events_read_back_with_their_attributes(provider):
    path = result(ATTRIBUTES, {"search": "x"}).save("In memory//found")
    assert path == "In memory//found"
    first, second = read(path)
    assert (first.start_time, first.stop_time) == (START, START + timedelta(days=5))
    assert first.meta == ATTRIBUTES and second.meta == {"search": "x"}


def test_default_path_uses_the_search_name(provider, monkeypatch):
    monkeypatch.setattr(catalog, "DEFAULT_PROVIDER", "In memory")
    assert result(ATTRIBUTES).save() == "In memory//JUICE alignments"
    assert len(read("In memory//JUICE alignments")) == 1


def test_default_provider_is_the_one_sciqlop_ships():
    assert catalog.DEFAULT_PROVIDER == "Catalogs (cocat-rs)"


def test_existing_catalog_is_kept_unless_replace(provider):
    result(ATTRIBUTES).save("In memory//found")
    with pytest.raises(FileExistsError, match="replace=True"):
        result({"a": 1}, {"a": 2}).save("In memory//found")
    assert [e.meta for e in read("In memory//found")] == [ATTRIBUTES]
    result({"a": 1}, {"a": 2}).save("In memory//found", replace=True)
    assert [e.meta for e in read("In memory//found")] == [{"a": 1}, {"a": 2}]


def test_an_empty_result_is_refused(provider):
    with pytest.raises(ConjunctionError, match="found nothing"):
        result().save("In memory//found")
    assert provider.catalogs() == []


def test_an_empty_result_can_replace(provider):
    result(ATTRIBUTES).save("In memory//found")
    result().save("In memory//found", replace=True)
    assert read("In memory//found") == []


class SignedOut:
    url, cookie, signed_in = "https://h", None, False

    async def projects(self):
        return None


def test_saving_says_what_to_switch_on_when_catalogs_are_off(provider):
    """The default provider is a plugin of SciQLop, which can be switched off."""
    with pytest.raises(ConjunctionError, match="Shared Catalogs.*Settings"):
        result(ATTRIBUTES).save()


def test_saving_where_nothing_exists_says_what_is_missing(provider):
    with pytest.raises(ConjunctionError, match="Provider not found: 'Elsewhere'"):
        result(ATTRIBUTES).save("Elsewhere//found")


@pytest.fixture
def cocat_project(qapp, tmp_path):
    """The provider SciQLop saves to by default, on a computer that never signed in."""
    pytest.importorskip("cocat_rs")
    from SciQLop.components.catalogs.backend.registry import CatalogRegistry
    from SciQLop.plugins.sciqlop_cocat.provider import CocatRsProvider
    p = CocatRsProvider(author="me", session=SignedOut(), cache_dir=tmp_path / "cache", local_dir=tmp_path / "local")
    p._name = "Cocat under test"
    asyncio.run(p.show_signed_out())
    yield p.name
    asyncio.run(p.close())
    CatalogRegistry.instance().unregister(p)


def test_cocat_keeps_every_attribute(cocat_project):
    path = result(ATTRIBUTES).save(f"{cocat_project}//found")
    event, = read(path)
    assert (event.start_time, event.stop_time) == (START, START + timedelta(days=5))
    assert {k: event.meta.get(k) for k in ATTRIBUTES} == ATTRIBUTES


def test_only_events_that_overlap_one_of_the_catalog_are_kept(provider):
    from sciqlop_conjunctions.api import ConjunctionsApi
    from .test_api import ORBITS, Conditions, search
    from sciqlop_conjunctions.conditions import BUILTIN
    from SciQLop.user_api.catalogs import catalogs
    c = ConjunctionsApi(Conditions(*BUILTIN))
    every = c.find(search(c, stop="2027-01-01"), orbits=ORBITS).events
    assert len(every) > 2
    second = every[1]
    catalogs.save("In memory//CMEs", [(second.stop - timedelta(minutes=1), second.stop + timedelta(days=1)),
                                      (every[2].stop + timedelta(hours=1), every[2].stop + timedelta(hours=2))])
    found = c.find(search(c, stop="2027-01-01", during="In memory//CMEs"), orbits=ORBITS)
    assert [e.start for e in found.events] == [second.start]
    assert "In memory//CMEs" in catalog.paths()


def test_a_catalog_that_is_gone_is_named(provider):
    with pytest.raises(ConjunctionError, match="no catalog named 'In memory//gone'"):
        catalog.intervals("In memory//gone")


def test_a_catalog_that_did_not_load_is_not_an_empty_answer(provider, monkeypatch):
    """SciQLop gives no event, and no error, when a download failed."""
    from SciQLop.user_api.catalogs import catalogs
    catalogs.save("In memory//empty", [])
    with pytest.raises(ConjunctionError, match="has no event, or could not be loaded"):
        catalog.intervals("In memory//empty")
    catalogs.save("In memory//slow", [(START, START + timedelta(days=1))])
    monkeypatch.setattr(type(catalogs), "_still_loading", lambda self, path: True)
    with pytest.raises(ConjunctionError, match="still loading"):
        catalog.intervals("In memory//slow")


def test_a_catalog_whose_name_sciqlop_cannot_read_is_explained(provider):
    with pytest.raises(ConjunctionError, match="cannot read the catalog 'In memory//ACE/Wind list'"):
        catalog.intervals("In memory//ACE/Wind list")


def found_by(c, **kwargs):
    from .test_api import ORBITS, search
    return c.find(search(c, stop="2027-01-01", **kwargs), orbits=ORBITS)


@pytest.fixture
def conjunctions(qapp):
    from sciqlop_conjunctions.api import ConjunctionsApi
    from sciqlop_conjunctions.conditions import BUILTIN
    from .test_api import Conditions
    return ConjunctionsApi(Conditions(*BUILTIN))


def test_a_saved_catalog_can_be_opened_again(cocat_project, conjunctions):
    from .test_api import ORBITS
    first = found_by(conjunctions)
    again = conjunctions.load(first.save(f"{cocat_project}//mine"), orbits=ORBITS)
    assert again.search == first.search and again.warnings == ()
    assert [(e.start, e.stop, e.partners) for e in again.events] == [(e.start, e.stop, e.partners) for e in first.events]
    assert again.events[0].attributes == first.events[0].attributes
    assert set(again.curves) == set(first.curves)


def test_what_was_changed_by_hand_is_kept(provider, conjunctions):
    from SciQLop.user_api.catalogs import catalogs
    from .test_api import ORBITS
    path = found_by(conjunctions).save("In memory//mine")
    events = list(catalogs.get(path))
    count = len(events)
    assert count > 2
    shorter = events[1].start_time + timedelta(hours=1)
    catalogs.save(path, [(e.start_time if i else shorter, e.stop_time, {**e.meta, "comment": "nice shock"}) for i, e in enumerate(events[1:])])
    again = conjunctions.load(path, orbits=ORBITS)
    assert len(again.events) == count - 1 and again.events[0].start == shorter.replace(tzinfo=timezone.utc)
    assert again.events[0].attributes["comment"] == "nice shock"


def test_events_from_elsewhere_are_not_lost_silently(provider, conjunctions):
    from SciQLop.user_api.catalogs import catalogs
    from .test_api import ORBITS
    path = found_by(conjunctions).save("In memory//mine")
    count = len(catalogs.get(path))
    catalogs.save(path, [*catalogs.get(path), (START, START + timedelta(days=1), {"by": "hand"})])
    again = conjunctions.load(path, orbits=ORBITS)
    assert len(again.events) == count
    assert again.warnings == ("1 event of this catalog comes from elsewhere: it is not shown, and replacing the catalog would remove it",)


def test_a_catalog_from_elsewhere_cannot_be_opened(provider, conjunctions):
    from SciQLop.user_api.catalogs import catalogs
    catalogs.save("In memory//CMEs", [(START, START + timedelta(days=1), {"by": "hand"})])
    with pytest.raises(ConjunctionError, match="'In memory//CMEs' was not saved by a search of conjunctions"):
        conjunctions.load("In memory//CMEs")


def test_a_catalog_whose_search_was_damaged_is_explained(provider, conjunctions):
    from SciQLop.user_api.catalogs import catalogs
    catalogs.save("In memory//bad", [(START, START + timedelta(days=1), {catalog.SEARCH: "{}", "partners": "Earth"})])
    with pytest.raises(ConjunctionError, match="cannot read the search of 'In memory//bad'"):
        conjunctions.load("In memory//bad")


def test_an_orbit_that_is_gone_is_named(provider, conjunctions):
    from .test_api import ORBITS
    result = found_by(conjunctions)
    lost = result.events[0].partners[0]

    def gone(times, frame):
        from sciqlop_conjunctions.model import OrbitError
        raise OrbitError(lost, "no more")
    path = result.save("In memory//mine")
    with pytest.raises(ConjunctionError, match=lost):
        conjunctions.load(path, orbits={**ORBITS, lost: gone})
