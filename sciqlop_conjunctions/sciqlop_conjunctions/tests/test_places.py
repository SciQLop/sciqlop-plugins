from datetime import datetime, timezone

import numpy as np
import pytest

from sciqlop_conjunctions import engine
from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.model import OrbitError, Search
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit
from sciqlop_conjunctions.places import earth, places, spiral, spiral_speed, with_places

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


def test_places_are_in_the_middle_of_the_event():
    result = find()
    event = result.events[0]
    here, there = places(result.search, event)
    middle = (event.start.timestamp() + event.stop.timestamp()) / 2
    assert (here.body, there.body) == ("R", "A") and here.when == there.when == pytest.approx(middle, abs=1)
    x, y, _ = ORBITS["R"](np.array([middle]), "HCI")[0]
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


def test_the_spiral_uses_the_wind_of_the_event():
    from dataclasses import replace
    event = find().events[0]
    speed = lambda **a: spiral_speed(replace(event, attributes=a))
    assert speed() == 400
    assert speed(parker_connection_wind_speed=350.0) == 350
    assert speed(same_plasma_wind_speed=300.0, same_plasma_start_wind_speed=600.0, same_plasma_stop_wind_speed=400.0) == 500
    assert speed(parker_connection_wind_speed=350.0, reference_measured_wind_speed=310.0) == 310
