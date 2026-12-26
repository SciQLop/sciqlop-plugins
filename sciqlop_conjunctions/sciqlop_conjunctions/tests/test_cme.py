"""The same CME at several spacecraft, from one list of CMEs per spacecraft."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

pytest.importorskip("SciQLop")

from sciqlop_conjunctions import cme
from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.cme import BY_HAND, FITS, Cme, SameCmeParams
from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.model import ConjunctionError
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit

from .test_api import Conditions
from .test_catalog import provider  # noqa: F401

START = datetime(2022, 1, 1, tzinfo=timezone.utc)
T0, HOUR = START.timestamp(), 3600.0
LISTS = "In memory//HELIO4CAST//ICMECAT//"
LINEUPS = "In memory//HELIO4CAST//LineupCAT//LineupCAT"
ORBITS = {"Solar Orbiter": CircularOrbit(0.5, 0.0, T0), "WIND": CircularOrbit(1, 0.1, T0), "Stereo-A": CircularOrbit(0.97, 2.0, T0),
          "JUICE": CircularOrbit(0.9, 0.1, T0)}


def at(hours):
    return START + timedelta(hours=hours)


def save(body, *spans, **attributes):
    from SciQLop.user_api.catalogs import catalogs
    path = body if "//" in body else f"{LISTS}{body}"
    catalogs.save(path, [(at(start), at(stop), attributes) for start, stop in spans])
    return path


def link(*rows):
    from SciQLop.user_api.catalogs import catalogs
    catalogs.save(LINEUPS, [(at(when), at(when), {"spacecraft": body, "lineupcat_id": id}) for id, body, when in rows])


@pytest.fixture
def c(provider):  # noqa: F811
    return ConjunctionsApi(Conditions(*BUILTIN))


def find(c, reference="Solar Orbiter", partners=("WIND",), days=30, conditions=None, **kwargs):
    search = c.Search(name="s", reference=reference, partners=partners, start=START, stop=START + timedelta(days=days),
                      conditions=conditions or [c.same_cme()], **kwargs)
    return c.find(search, orbits=ORBITS)


def spans(result):
    return [((e.start - START).total_seconds() / HOUR, (e.stop - START).total_seconds() / HOUR) for e in result.events]


# half an au at 300 to 1000 km/s takes 69 to 21 hours, give or take 12

def matched(here, there, linked=(), **params):
    def cmes(starts):
        return [Cme(s * HOUR, (s + 10) * HOUR) for s in starts]
    pairs = cme.matched(cmes(here), cmes(there), np.full(len(here), 0.5 * AU_KM), np.full(len(there), AU_KM), set(linked),
                        SameCmeParams(**params))
    return [(p.here, p.there, p.link) for p in pairs]


@pytest.mark.parametrize("delay, fits", [(5, False), (12, True), (45, True), (80, True), (90, False), (-45, False)])
def test_a_cme_must_have_the_time_to_travel(delay, fits):
    assert matched([100], [100 + delay]) == ([(0, 0, FITS)] if fits else [])


def test_a_partner_closer_to_the_sun_sees_it_before():
    found = cme.matched([Cme(100 * HOUR, 110 * HOUR)], [Cme(55 * HOUR, 60 * HOUR), Cme(145 * HOUR, 150 * HOUR)],
                        np.array([AU_KM]), np.array([0.5 * AU_KM] * 2), set(), SameCmeParams())
    assert [(p.here, p.there) for p in found] == [(0, 0)]


def test_the_most_typical_arrival_is_kept_and_the_others_are_counted():
    pair, = cme.matched([Cme(0, HOUR)], [Cme(t * HOUR, (t + 1) * HOUR) for t in (15, 44, 78, 200)], np.array([0.5 * AU_KM]),
                        np.full(4, AU_KM), set(), SameCmeParams())
    assert (pair.there, pair.candidates) == (1, 3)


def test_a_link_made_by_hand_comes_first_whatever_the_delay():
    assert matched([0], [45, 100], linked=[(0, 1)]) == [(0, 1, BY_HAND)]


def test_a_cme_linked_by_hand_to_another_one_is_not_a_candidate():
    assert matched([0, 10], [45], linked=[(1, 0)]) == [(1, 0, BY_HAND)]


def test_only_the_links_made_by_hand():
    assert matched([0, 200], [45, 245], linked=[(0, 0)], by_hand_only=True) == [(0, 0, BY_HAND)]


def test_the_speeds_and_the_margin_can_be_changed():
    assert matched([0], [90], slowest=200) == [(0, 0, FITS)] and matched([0], [90], margin=24) == [(0, 0, FITS)]
    with pytest.raises(ValueError, match="fastest"):
        SameCmeParams(slowest=800, fastest=500)


def test_an_event_is_a_whole_cme_of_the_reference_with_its_own_times(c):
    save("Solar Orbiter", (100.05, 117.25), (400, 420))
    save("Wind", (143.1, 170.3), (600, 620))
    result = find(c)
    assert spans(result) == pytest.approx([(100.05, 117.25)])
    event, = result.events
    a = event.attributes
    assert event.partners == ("WIND",) and not a["truncated"] and not a["has_gap"]
    assert [datetime.fromisoformat(a[f"partner_{end}"]) for end in ("start", "stop")] == [at(143.1), at(170.3)]
    assert a["same_cme_link"] == FITS and a["same_cme_candidates"] == 1
    assert a["same_cme_travel_speed_km_s"] == pytest.approx(0.5 * AU_KM / (43.05 * HOUR), rel=0.01)
    assert (a["same_cme_reference_list"], a["same_cme_partner_list"]) == (LISTS + "Solar Orbiter", LISTS + "Wind")
    assert a["same_cme_closest"] < 10 and a["partner_distance_au"] == pytest.approx(1, abs=0.01)
    assert all(isinstance(value, (str, bool, int, float)) for value in a.values())


def test_spacecraft_too_far_apart_do_not_see_the_same_cme(c):
    save("Solar Orbiter", (100, 117))
    save("STEREO-A", (143, 170))
    assert find(c, partners=["Stereo-A"]).events == ()
    assert len(find(c, partners=["Stereo-A"], conditions=[c.same_cme(max=180)]).events) == 1


def test_a_link_made_by_hand_is_found_by_spacecraft_and_start(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170), (150, 180))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 150), ("M1", "HIA", 60), ("M2", "Wind", 143))
    event, = find(c).events
    assert event.attributes["same_cme_link"] == BY_HAND and event.attributes["partner_start"].startswith("2022-01-07T06:00")


def test_two_cmes_that_follow_or_overlap_stay_two_events(c):
    save("Solar Orbiter", (100, 117), (117, 130), (129, 140))
    save("Wind", (140, 156), (158, 170), (172, 180))
    link(*((f"M{i}", body, when) for i, pair in enumerate([(100, 140), (117, 158), (129, 172)])
           for body, when in zip(("SolarOrbiter", "Wind"), pair)))
    result = find(c)
    np.testing.assert_allclose(spans(result), [(100, 117), (117, 129), (129, 140)], atol=0.001)
    assert [e.attributes["partner_start"][:13] for e in result.events] == ["2022-01-06T20", "2022-01-07T14", "2022-01-08T04"]


def test_every_partner_must_see_it_when_all_are_asked(c):
    save("Solar Orbiter", (100, 117), (300, 320))
    save("Wind", (143, 170), (343, 350))
    save("In memory//mine", (135, 150))
    every = c.same_cme(catalogs={"JUICE": "In memory//mine"})
    event, = find(c, partners=["WIND", "JUICE"], match="all", conditions=[every]).events
    assert event.partners == ("WIND", "JUICE")
    assert event.attributes["WIND_same_cme_link"] == FITS and event.attributes["JUICE_partner_start"].startswith("2022-01-06T15")
    assert len(find(c, partners=["WIND", "JUICE"], conditions=[every]).events) == 3


def test_it_combines_with_another_condition(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    assert len(find(c, conditions=[c.same_cme(), c.radial_alignment(max=30)]).events) == 1
    assert find(c, conditions=[c.same_cme(), c.radial_alignment(min=170)]).events == ()


def test_the_earth_uses_the_list_of_wind_and_venus_that_of_venus_express():
    paths = [LISTS + "Wind", LISTS + "VEX", LISTS + "Ulysses", "P//Mine//Wind"]
    assert cme.default_list("Earth", paths) == cme.default_list("WIND", paths) == LISTS + "Wind"
    assert cme.default_list("Venus", paths) == LISTS + "VEX" and cme.default_list("ULYSSES", paths) == LISTS + "Ulysses"
    assert cme.default_list("JUICE", paths) is None


def test_a_partner_without_a_list_is_named_and_the_others_are_searched(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    result = find(c, partners=["WIND", "JUICE"])
    assert len(result.events) == 1 and result.failed == ("JUICE",)
    assert "JUICE: no list of its CMEs" in result.warnings[-1] or any("JUICE: no list of its CMEs" in w for w in result.warnings)


def test_without_any_list_the_way_to_get_them_is_said(c):
    with pytest.raises(ConjunctionError, match="Solar Orbiter: no list of its CMEs.*[Ss]ign in"):
        find(c)


def test_a_period_the_list_does_not_cover_is_said(c):
    save("Solar Orbiter", (100, 117), (120, 130))
    save("Wind", (143, 170), (5000, 5010))
    assert find(c, days=60).warnings == ()  # some weeks without a CME are usual
    assert find(c, days=100).warnings == ("Solar Orbiter: its list of CMEs goes from 2022-01-05 to 2022-01-06, nothing is known outside",)


def test_a_list_without_any_cme_in_the_period_is_not_an_empty_answer(c):
    save("Solar Orbiter", (5000, 5010))
    save("Wind", (143, 170))
    with pytest.raises(ConjunctionError, match="Solar Orbiter: its list has no CME in this period; it goes from 2022-07-28 to 2022-07-28"):
        find(c)


def test_a_cme_cut_by_the_period_says_so(c):
    save("Solar Orbiter", (-10, 12))
    save("Wind", (33, 50))
    event, = find(c).events
    assert spans(find(c)) == pytest.approx([(0, 12)]) and event.attributes["truncated"]


def test_a_saved_search_comes_back_with_its_events(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    path = find(c).save("In memory//found")
    again = c.load(path, orbits=ORBITS)
    assert len(again.events) == 1 and "WIND" in again.curves


def test_what_the_lists_cover(c):
    save("Solar Orbiter", (100, 117), (400, 420))
    save("Wind", (143, 170))
    assert c.cme_lists(["Solar Orbiter", "WIND", "JUICE"]) == {"Solar Orbiter": (at(100), at(420)), "WIND": (at(143), at(170))}


def test_positions_are_asked_in_the_inertial_frame(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    seen = set()

    def spy(orbit):
        def position(times, frame):
            seen.add(frame)
            return orbit(times, frame)
        return position
    search = c.Search(name="s", reference="Solar Orbiter", partners=["WIND"], start=START, stop=at(400), conditions=[c.same_cme()])
    c.find(search, orbits={body: spy(orbit) for body, orbit in ORBITS.items()})
    assert seen == {"HCI"}


def test_a_cme_that_reaches_the_partner_after_the_period_counts(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    assert len(find(c, days=5).events) == 1


def shown(result):
    from sciqlop_conjunctions.presentation import columns, rows
    conditions = {k.id: k for k in BUILTIN}
    titles = [k.title for k in columns(result, conditions)]
    return [dict(zip(titles, (cell.text for cell in row))) for row in rows(result, conditions)]


def test_the_table_says_how_the_cmes_are_linked(c):
    save("Solar Orbiter", (100, 117), (300, 320))
    save("Wind", (143, 170), (343, 350), (348, 360))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 143))
    first, second = shown(find(c))
    assert (first["Same CME"], second["Same CME"]) == ("by hand (LineupCAT)", "possible: arrival time fits, 2 candidates")
    assert 450 < float(first["Speed between the two (km/s)"]) < 500


def test_no_speed_between_neighbours(c):
    orbits = {**ORBITS, "JUICE": CircularOrbit(0.99, 0.1, T0)}
    save("Wind", (100, 117))
    mine = save("In memory//mine", (101, 117))
    search = c.Search(name="s", reference="WIND", partners=["JUICE"], start=START, stop=at(400), conditions=[c.same_cme(catalogs={"JUICE": mine})])
    row, = shown(c.find(search, orbits=orbits))
    assert row["Speed between the two (km/s)"] == "not known"


def test_the_events_linked_by_hand_can_be_ticked(c):
    from sciqlop_conjunctions.presentation import picks
    save("Solar Orbiter", (100, 117), (300, 320))
    save("Wind", (143, 170), (343, 350))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 143))
    assert dict(picks(find(c).events))["Those linked by hand"] == (0,)


def test_finding_nothing_does_not_blame_the_angle(c):
    from sciqlop_conjunctions.presentation import closest_approaches
    save("Solar Orbiter", (100, 117))
    save("Wind", (400, 410))
    line, = closest_approaches(find(c), {k.id: k for k in BUILTIN})
    assert line == "WIND: the angle is within the limit at times, but no CME listed at both can be the same"


def test_the_angle_and_the_best_time_are_those_of_the_arrival(c):
    """Touching CMEs look at the partner at very different times: nothing may be guessed from one to the other."""
    from sciqlop_conjunctions.conditions import FRAME, angle
    from sciqlop_conjunctions.presentation import about
    save("Solar Orbiter", (100, 144), (144, 154))
    save("Wind", (125, 130), (210, 220))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 125), ("M2", "SolarOrbiter", 144), ("M2", "Wind", 210))
    for event, here, there in zip(find(c).events, (100, 144), (125, 210)):
        p, q = (ORBITS[body](np.array([at(h).timestamp()]), FRAME) for body, h in (("Solar Orbiter", here), ("WIND", there)))
        assert event.attributes["same_cme_closest"] == pytest.approx(angle(p, q)[0], abs=0.02)
        assert event.attributes["partner_at_best"] == event.attributes["partner_start"]
        assert about(event).startswith(f"The CME arrives on {at(here):%Y-%m-%d} at {at(here):%H:%M} UTC.")


def test_its_speed_is_not_that_of_the_wind(c):
    save("Solar Orbiter", (100, 117))
    save("Wind", (125, 170))
    event, = find(c).events
    assert event.attributes["same_cme_travel_speed_km_s"] > 800 and event.attributes["reference_footpoint_speed_km_s"] == 400


def test_a_speed_no_cme_has_is_not_shown(c):
    """Seen almost at once by both: it is wide, it did not go from one to the other."""
    save("Solar Orbiter", (100, 117))
    save("Wind", (102, 120))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 102))
    row, = shown(find(c))
    assert row["Speed between the two (km/s)"] == "not known" and "Angle (deg)" in row


def test_the_name_of_a_cme_keeps_its_capitals(c):
    from sciqlop_conjunctions.presentation import default_name, search_text
    save("Solar Orbiter", (100, 117))
    save("Wind", (143, 170))
    asked, conditions = find(c).search, {k.id: k for k in BUILTIN}
    assert default_name(asked, conditions).endswith("sees the same CME") and search_text(asked, conditions).endswith("sees the same CME")


def save_mixed(path, *rows):
    from SciQLop.user_api.catalogs import catalogs
    catalogs.save(path, [(at(start), at(stop), {"spacecraft": body}) for body, start, stop in rows])
    return path


def test_a_catalog_of_several_spacecraft_gives_those_of_the_one_asked(c):
    save("Wind", (143, 170), (343, 370))
    mixed = save_mixed("In memory//all", ("SolarOrbiter", 100, 117), ("STEREO-A", 110, 130), ("PSP", 300, 317))
    assert spans(find(c, conditions=[c.same_cme(catalogs={"Solar Orbiter": mixed})])) == [(100, 117)]


def test_a_catalog_of_other_spacecraft_is_refused(c):
    save("Wind", (143, 170))
    mixed = save_mixed("In memory//all", ("STEREO-A", 110, 130), ("PSP", 100, 117))
    with pytest.raises(ConjunctionError, match="CMEs of PSP, STEREO-A, not its own"):
        find(c, conditions=[c.same_cme(catalogs={"Solar Orbiter": mixed})])


def test_a_catalog_of_one_spacecraft_is_taken_as_it_is(c):
    """Whoever chose it knows why, for example ACE for Wind."""
    save("Wind", (143, 170))
    other = save_mixed("In memory//one", ("SolO MAG", 100, 117))
    assert spans(find(c, conditions=[c.same_cme(catalogs={"Solar Orbiter": other})])) == [(100, 117)]


def test_links_by_hand_are_found_with_another_list(c):
    """Whose authors saw the same CME start some hours apart."""
    mine = save("In memory//mine", (96, 117), (130, 140))
    save("Wind", (143, 170), (175, 190))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 175))
    first = find(c, conditions=[c.same_cme(catalogs={"Solar Orbiter": mine})]).events[0]
    assert first.attributes["same_cme_link"] == BY_HAND and first.attributes["partner_start"].startswith(f"{at(175):%Y-%m-%dT%H}")


def test_a_link_by_hand_is_not_stretched_to_another_cme(c):
    mine = save("In memory//mine", (60, 80), (130, 140))
    save("Wind", (143, 170))
    link(("M1", "SolarOrbiter", 100), ("M1", "Wind", 143))
    result = find(c, conditions=[c.same_cme(catalogs={"Solar Orbiter": mine})])
    assert all(e.attributes["same_cme_link"] != BY_HAND for e in result.events)


def test_a_reference_list_of_instants_is_refused(c):
    save("Wind", (143, 170))
    shocks = save("In memory//shocks", (100, 100), (200, 200))
    with pytest.raises(ConjunctionError, match="start and the stop"):
        find(c, conditions=[c.same_cme(catalogs={"Solar Orbiter": shocks})])


def test_the_times_in_a_cme_are_known_from_the_usual_lists(c):
    from sciqlop_conjunctions.cme import in_a_cme, usual_cmes
    save("Solar Orbiter", (100, 117), (400, 420))
    hours = np.array([at(h).timestamp() for h in (70, 77, 110, 131, 133, 300)])
    assert in_a_cme(usual_cmes("Solar Orbiter"), hours).tolist() == [False, True, True, True, False, False]
    assert usual_cmes("JUICE") is None and in_a_cme(None, hours) is None
    assert in_a_cme(usual_cmes("Solar Orbiter"), np.array([at(5000).timestamp()])) is None  # after the end of the list


def test_lists_that_cannot_be_read_are_only_missing(monkeypatch):
    from sciqlop_conjunctions import catalog

    def broken():
        raise RuntimeError("must run on the main thread")
    monkeypatch.setattr(catalog, "paths", broken)
    assert cme.usual_cmes("Solar Orbiter") is None
