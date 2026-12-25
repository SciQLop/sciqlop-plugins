"""Far from the Sun's equator, a field line turns by as many degrees of longitude as at the equator: rotation x distance / speed.

A cosine of the latitude there is a known mistake, corrected in Solar-MACH: https://doi.org/10.3389/fspas.2022.1058810"""
import numpy as np
import pytest

from sciqlop_conjunctions.conditions import PARKER_CONNECTION, WindParams
from sciqlop_conjunctions.footpoints import foot
from sciqlop_conjunctions.orbits import AU_KM
from sciqlop_conjunctions.places import Place, spiral

LATITUDES = pytest.mark.parametrize("latitude", [0.0, 7.0, -30.0, 60.0])
SPEED = 400.0
TURN_IN_ONE_AU = 360 / 25.38 / 86400 * AU_KM / SPEED  # degrees, 61.4
WHEN = 1.6e9


def _orbit(distance, longitude, latitude):
    lon, lat = np.radians([longitude, latitude])
    position = distance * AU_KM * np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    return lambda times, frame: np.tile(position, (len(times), 1))


@LATITUDES
def test_two_spacecraft_on_one_field_line_are_connected(latitude):
    outer, inner = _orbit(1.0, 10, latitude), _orbit(0.3, 10 + 0.7 * TURN_IN_ONE_AU, latitude)
    found = PARKER_CONNECTION.evaluate(outer, inner, np.array([WHEN]), WindParams(wind_speed=SPEED))
    assert found.value[0] == pytest.approx(0, abs=1e-6)


@LATITUDES
def test_the_line_on_the_map_turns_the_same(latitude):
    longitudes, _ = spiral(Place("Ulysses", WHEN, 10, latitude, 1.0), SPEED, reach=1.0)
    assert longitudes[0] - longitudes[-1] == pytest.approx(TURN_IN_ONE_AU)


@LATITUDES
def test_the_foot_on_the_sun_is_where_the_line_of_the_map_ends(latitude):
    there = Place("Ulysses", WHEN, 10, latitude, 1.0)
    below = Place("Ulysses", WHEN, float(spiral(there, SPEED, reach=1.0)[0][0]), latitude, 0.0)
    assert foot(there, SPEED).longitude == pytest.approx(foot(below, SPEED).longitude, abs=1e-3)
    assert foot(there, SPEED).latitude == latitude
