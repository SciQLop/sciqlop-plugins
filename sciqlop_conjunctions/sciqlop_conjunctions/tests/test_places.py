from datetime import datetime, timezone

import numpy as np
import pytest

from sciqlop_conjunctions import engine
from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.model import OrbitError, Search
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit
from sciqlop_conjunctions.places import earth, places, spiral, wind, with_places

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
DAY = 86400.0
ORBITS = {"R": CircularOrbit(1, 0, T0), "A": CircularOrbit(0.5, 1, T0), "B": CircularOrbit(0.72, 5.4, T0)}
CONDITIONS = {c.id: c for c in BUILTIN}


def find(condition="radial_alignment", partners=("A",), orbits=ORBITS.__getitem__, **kwargs):
    search = Search(name="s", reference="R", partners=partners, start="2024-01-01", stop="2024-12-01",
                    conditions=[{"id": f"sciqlop_conjunctions.{condition}"}], **kwargs)
    return with_places(engine.find(search, CONDITIONS, orbits), orbits)


def test_an_event_says_how_far_from_the_sun_each_spacecraft_is():
    a = find().events[0].attributes
    assert a["reference_distance_au"] == pytest.approx(1) and a["partner_distance_au"] == pytest.approx(0.5)


def test_each_partner_has_its_own_distance_when_all_are_needed():
    a = find("latitude_difference", ("A", "B"), match="all").events[0].attributes
    assert a["A_partner_distance_au"] == pytest.approx(0.5) and a["B_partner_distance_au"] == pytest.approx(0.72)


def test_places_are_at_the_closest_approach():
    result = find()
    event = result.events[0]
    here, there = places(result.search, event)
    closest = datetime.fromisoformat(event.attributes["radial_alignment_closest_time"]).timestamp()
    assert (here.body, there.body) == ("R", "A") and here.when == there.when == pytest.approx(closest, abs=1)
    x, y, _ = ORBITS["R"](np.array([closest]), "HCI")[0]
    assert here.longitude == pytest.approx(np.degrees(np.arctan2(y, x)), abs=1e-6)


def test_the_same_plasma_puts_the_partner_where_it_sees_it():
    result = find("same_plasma")
    here, there = places(result.search, result.events[0])
    assert (there.when - here.when) / DAY == pytest.approx(-0.5 * AU_KM / 400 / DAY, rel=0.05)
    assert abs((here.longitude - there.longitude + 180) % 360 - 180) < 5


def test_an_event_without_positions_is_kept():
    def orbits(body):
        def orbit(times, frame):
            if len(times) < 100:
                raise OrbitError(body, "no more")
            return ORBITS[body](times, frame)
        return orbit
    result = find(orbits=orbits)
    assert result.events and "reference_distance_au" not in result.events[0].attributes
    assert places(result.search, result.events[0]) == []


@pytest.mark.parametrize("when, longitude, distance", [("2020-09-27", None, 1.0020), ("2024-01-03", None, 0.98331)])
def test_the_earth_is_near_its_known_distance(when, longitude, distance):
    place = earth(datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp())
    assert place.distance == pytest.approx(distance, abs=0.0005)


def test_a_spiral_goes_through_its_spacecraft_and_trails_behind_outwards():
    result = find()
    here = places(result.search, result.events[0])[0]
    longitudes, distances = spiral(here, 400.0, 2.0)
    assert np.interp(here.distance, distances, longitudes) == pytest.approx(here.longitude, abs=0.5)
    assert longitudes[0] > longitudes[-1] and distances[-1] == pytest.approx(2)
    one_au = np.interp(1.0, distances, longitudes) - np.interp(0.0, distances, longitudes)
    assert one_au == pytest.approx(-14.18 * AU_KM / 400 / DAY, rel=0.02)


def winds(**attributes):
    from dataclasses import replace
    result = find()
    return wind(result.search, replace(result.events[0], attributes=attributes))


def test_the_spirals_use_the_wind_the_event_was_found_with():
    assert winds().speeds == {"R": 400, "A": 400} and winds().source == "usual speed"
    assert winds(parker_connection_wind_speed=350.0).speeds == {"R": 350, "A": 350}
    ranged = winds(same_plasma_wind_speed=300.0, same_plasma_start_wind_speed=600.0, same_plasma_stop_wind_speed=400.0)
    assert ranged.speeds == {"R": 500, "A": 500} and ranged.source == "searched"


def test_each_spacecraft_has_the_spiral_of_its_measured_wind_like_the_table():
    both = winds(parker_connection_wind_speed=350.0, reference_measured_wind_speed=300.0, partner_measured_wind_speed=600.0)
    assert both.speeds == {"R": 300, "A": 600} and both.source == "measured"
    assert winds(parker_connection_wind_speed=350.0, partner_measured_wind_speed=300.0).speeds == {"R": 300, "A": 300}


def test_a_joined_event_is_shown_during_a_conjunction():
    result = find(orbits={"R": ORBITS["R"], "A": CircularOrbit(0.3, 1, T0)}.__getitem__, merge_gap=90 * DAY)
    here, there = places(result.search, result.events[0])
    assert abs((here.longitude - there.longitude + 180) % 360 - 180) < 1


def test_a_gap_in_an_orbit_does_not_remove_a_spacecraft():
    whole = find("same_plasma").events[0]
    middle = (whole.start.timestamp() + whole.stop.timestamp()) / 2

    def orbits(body):
        def orbit(times, frame):
            hole = (body == "R") & (np.abs(times - middle) < 2 * 3600)
            return np.where(hole[:, None], np.nan, ORBITS[body](times, frame))
        return orbit
    result = find("same_plasma", orbits=orbits, merge_gap=DAY)
    assert result.events[0].attributes["has_gap"]
    assert [p.body for p in places(result.search, result.events[0])] == ["R", "A"]


def test_the_sun_is_at_no_distance_from_itself():
    orbits = {"R": lambda times, frame: np.zeros((len(times), 3)), "A": ORBITS["A"]}
    search = Search(name="s", reference="Sun", partners=("A",), start="2024-01-01", stop="2024-02-01",
                    conditions=[{"id": "sciqlop_conjunctions.distance", "limit": {"max": 1}}])
    by_name = {"Sun": orbits["R"], "A": orbits["A"]}.__getitem__
    result = with_places(engine.find(search, CONDITIONS, by_name), by_name)
    assert [(p.body, p.distance) for p in places(search, result.events[0])] == [("Sun", 0), ("A", pytest.approx(0.5))]


@pytest.mark.parametrize("names", [("same_plasma",), ("radial_alignment", "same_plasma")])
def test_with_a_range_of_speeds_the_partner_is_where_the_plasma_arrives(names):
    """The best speed changes during the event: the arrival is not a straight line from its start to its stop."""
    orbits = {"R": CircularOrbit(0.1, 0.0, T0), "A": CircularOrbit(1.0, 1.0, T0)}
    wide = {"wind_speed": 300, "wind_speed_max": 600}
    search = Search(name="s", reference="R", partners=("A",), start="2024-01-01", stop="2024-03-01", conditions=[
        {"id": f"sciqlop_conjunctions.{n}", "params": wide if n == "same_plasma" else {}, "limit": {"max": 60 if len(names) > 1 else 5}}
        for n in names])
    result = with_places(engine.find(search, CONDITIONS, orbits.__getitem__), orbits.__getitem__)
    times, angles = result.curves["A"]["sciqlop_conjunctions.same_plasma"]
    assert result.events
    for event in result.events:
        here, there = places(search, event)
        r, p = (orbits[x.body](np.array([x.when]), "HCI")[0] for x in (here, there))
        angle = np.degrees(np.arccos(r @ p / np.linalg.norm(r) / np.linalg.norm(p)))
        assert angle == pytest.approx(np.interp(here.when, times, angles), abs=0.1)
