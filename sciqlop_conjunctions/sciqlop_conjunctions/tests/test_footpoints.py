from datetime import datetime, timezone

import pytest

from sciqlop_conjunctions.footpoints import feet, foot, with_feet
from sciqlop_conjunctions.orbits import AU_KM
from sciqlop_conjunctions.places import Place, earth
from sciqlop_conjunctions.presentation import field_lines
from sciqlop_conjunctions.tests.test_places import DAY, find

from dataclasses import replace


def at(day: str) -> float:
    return datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()


def straight(place: Place):
    """So fast that the field line does not turn."""
    return foot(place, 1e9)


def test_the_longitude_is_the_one_of_the_almanac():
    """Meeus, Astronomical Algorithms, example 29.a: 238.63 degrees, as seen from the Earth 8.3 minutes later (0.08 degree)."""
    assert straight(earth(at("1992-10-13"))).longitude == pytest.approx(238.63 - 0.08, abs=0.03)


@pytest.mark.parametrize("start, rotation", [("2020-09-08", 2235), ("2020-10-06", 2236), ("2003-05-01T12:00", 2002)])
def test_the_rotation_changes_when_the_earth_is_at_longitude_zero(start, rotation):
    assert straight(earth(at(start))).rotation == rotation


def test_the_rotation_is_never_off_around_its_start():
    turns = [straight(earth(at("2020-08-01") + hour * 3600.0)) for hour in range(24 * 60)]
    for before, after in zip(turns, turns[1:]):
        wrapped = after.longitude > before.longitude
        assert after.rotation - before.rotation == int(wrapped)


def test_a_slower_wind_left_the_sun_from_further_west():
    here = Place("R", at("2024-01-01"), 100.0, 3.0, 1.0)
    fast, slow = foot(here, 800.0), foot(here, 400.0)
    assert (slow.longitude - fast.longitude) % 360 == pytest.approx(14.1844 * AU_KM / 800 / DAY, abs=0.01)
    assert slow.latitude == 3.0


def test_connected_spacecraft_have_the_same_foot():
    result = find("parker_connection")
    for event in result.events:
        here, there = feet(result.search, event).values()
        limit = event.attributes["parker_connection_closest"]
        assert abs((here.longitude - there.longitude + 180) % 360 - 180) == pytest.approx(limit, abs=0.05)


def test_the_feet_are_saved_and_follow_the_measured_wind():
    result = with_feet(find())
    event = result.events[0]
    before = event.attributes["reference_footpoint_carrington_longitude_deg"]
    assert isinstance(event.attributes["partner_footpoint_carrington_rotation"], int)
    measured = replace(event, attributes=event.attributes | {"reference_measured_wind_speed": 800.0})
    after = with_feet(replace(result, events=(measured,))).events[0].attributes["reference_footpoint_carrington_longitude_deg"]
    assert (before - after) % 360 == pytest.approx(14.1844 * AU_KM / 800 / DAY, abs=0.01)


def test_no_foot_where_field_lines_turn_too_many_times_nor_for_the_sun():
    result = find()
    for distance in (0.0, 30.0):
        event = replace(result.events[0], attributes=result.events[0].attributes | {"partner_distance_au": distance})
        assert list(feet(result.search, event)) == ["reference"]


def test_the_same_plasma_comes_from_one_place_whatever_was_measured():
    result = find("same_plasma")
    for event in result.events:
        event = replace(event, attributes=event.attributes | {"reference_measured_wind_speed": 250.0})
        here, there = feet(result.search, event).values()
        limit = event.attributes["same_plasma_closest"]
        assert abs((here.longitude - there.longitude + 180) % 360 - 180) == pytest.approx(limit, abs=0.05)
        assert here.speed == pytest.approx(400, rel=1e-3) and there.speed == here.speed


def test_the_speed_is_saved_without_changing_the_one_of_the_map():
    result = find("parker_connection")
    saved = with_feet(result)
    assert saved.events[0].attributes["partner_footpoint_speed_km_s"] == 400
    assert with_feet(saved).events == saved.events


def test_the_feet_make_a_sentence():
    result = find()
    here, there = feet(result.search, result.events[0]).values()
    here, there = replace(here, longitude=122.6, latitude=-4.4, rotation=2235), replace(there, longitude=359.7, latitude=0.2, rotation=2235)
    assert field_lines([here, there]) == ("With a wind of 400 km/s, field lines leave the Sun at Carrington longitude "
                                          "123°, latitude 4° south (R) and 0°, latitude 0° (A), in rotation 2235.")
    assert field_lines([here, replace(there, rotation=2234)]).endswith("in rotations 2234 and 2235.")
    assert field_lines([here, replace(there, speed=512.3)]).startswith("With a wind of 400 and 512 km/s, field lines")
    assert field_lines([here]).endswith("123°, latitude 4° south (R), in rotation 2235.")
    assert field_lines([]) == ""
