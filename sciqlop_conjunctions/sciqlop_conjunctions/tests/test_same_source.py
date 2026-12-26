"""Wind that left the same place on the Sun, seen by two spacecraft: https://doi.org/10.3847/1538-4357/ae80a4"""
import time
from dataclasses import replace

import numpy as np
import pytest

from sciqlop_conjunctions import engine
from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.conditions import SOLAR_ROTATION
from sciqlop_conjunctions.footpoints import feet, with_feet
from sciqlop_conjunctions.model import Limit, Search
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit
from sciqlop_conjunctions.places import with_places
from sciqlop_conjunctions.same_source import SAME_SOURCE, SourceParams

from .test_conditions import DAY, T, at

CONDITIONS = {c.id: c for c in BUILTIN}
A_TURN = 2 * np.pi / SOLAR_ROTATION / DAY  # 25.38 days


def value(reference, partner, **params):
    return SAME_SOURCE.evaluate(reference, partner, T[:50], SourceParams(**params))


def test_the_sun_turns_between_the_two_departures():
    """20 degrees apart: the same place passes below the second one 1.41 days later."""
    e = value(at(0.1, 0), at(1.0, 20), wind_speed=400)
    np.testing.assert_allclose(e.value, 0, atol=0.1)
    np.testing.assert_allclose(e.partner_times - T[:50], 0.9 * AU_KM / 400 + 20 / 360 * A_TURN * DAY, atol=600)


@pytest.mark.parametrize("longitude, days, expected", [(40, 2, 40 - 2 * 360 / A_TURN), (-40, 2, 40 - 2 * 360 / A_TURN),
                                                       (20, 1, 20 - 360 / A_TURN), (20, 0, 20)])
def test_a_place_seen_too_late_is_as_far_as_the_sun_has_not_turned(longitude, days, expected):
    np.testing.assert_allclose(value(at(0.1, 0), at(1.0, longitude), days=days).value, expected, atol=0.1)


def test_the_latitude_counts():
    np.testing.assert_allclose(value(at(0.1, 350, 1), at(1.0, 5, -5)).value, 6, atol=0.1)


@pytest.mark.parametrize("near, far", [(CircularOrbit(0.2, 0.0), CircularOrbit(0.9, 1.0)),
                                       (lambda times, frame: CircularOrbit(0.05, 0.0)(times, frame), CircularOrbit(0.9, 1.0))])
def test_it_is_found_from_either_side_even_when_one_turns_as_fast_as_the_sun(near, far):
    found = SAME_SOURCE.evaluate(near, far, T[:20000], SourceParams())
    pairs = found.value <= 5
    assert pairs.mean() > 0.02
    back = SAME_SOURCE.evaluate(far, near, np.sort(found.partner_times[pairs]), SourceParams())
    assert back.value.max() <= 5.2


def test_what_is_not_known_is_not_guessed():
    def with_a_gap(times, frame):
        positions = at(1.0, 0)(times, frame)
        positions[times < 100 * DAY] = np.nan
        return positions
    e = SAME_SOURCE.evaluate(at(0.1, 0), with_a_gap, T[:20000], SourceParams())
    assert np.isnan(e.value[T[:20000] < 90 * DAY]).all() and np.isfinite(e.value[T[:20000] > 100 * DAY]).all()
    nowhere = lambda times, frame: np.full((len(times), 3), np.nan)
    assert np.isnan(value(nowhere, at(1, 0)).value).all() and np.isnan(value(at(1, 0), nowhere).value).all()


def test_the_measured_speeds_and_the_days_are_used():
    slow = SAME_SOURCE.with_wind(at(0.1, 0), at(1.0, 40), T[:5], 300.0, 500.0, params=SourceParams(days=1))
    np.testing.assert_allclose(slow, 40 - 360 / A_TURN, atol=0.1)


def test_ten_years_take_seconds():
    times = np.arange(0, 10 * 365.25 * DAY, 600.0)
    start = time.perf_counter()
    SAME_SOURCE.evaluate(CircularOrbit(0.2, 0.0), CircularOrbit(0.9, 1.0), times, SourceParams())
    assert time.perf_counter() - start < 8


ORBITS = {"R": CircularOrbit(0.2, 0.0, 1704067200.0), "A": CircularOrbit(0.9, 1.0, 1704067200.0)}


@pytest.fixture(scope="module")
def result():
    search = Search(name="s", reference="R", partners=("A",), start="2024-01-01", stop="2024-07-01", conditions=[{"id": SAME_SOURCE.id}])
    return with_feet(with_places(engine.find(search, CONDITIONS, ORBITS.__getitem__), ORBITS.__getitem__))


def test_both_field_lines_of_an_event_leave_the_sun_at_the_same_place(result):
    assert len(result.events) > 1
    for event in result.events:
        here, there = feet(result.search, event).values()
        assert abs((here.longitude - there.longitude + 180) % 360 - 180) < 5.1 and here.speed == there.speed == 400


def test_the_partner_is_looked_at_during_all_the_time_it_sees_the_source(result):
    from sciqlop_conjunctions.engine import partner_interval
    for event in result.events:
        start, stop = partner_interval(event, "")
        assert start < stop
        best = np.datetime64(event.attributes["partner_at_best"].rstrip("Z")).astype("datetime64[ms]").astype(float) / 1e3
        assert start - 1 <= best <= stop + 1


def test_a_range_of_speeds_keeps_the_days():
    assert {v.days for v in SourceParams(wind_speed=300, wind_speed_max=600, days=1).variants(5)} == {1}


def test_it_is_offered_with_the_limits_agreed_with_astronomers():
    assert SAME_SOURCE in BUILTIN and SAME_SOURCE.default_limit == Limit(max=5) and SourceParams().days == 2


def test_the_feet_stay_together_once_the_wind_is_measured(result):
    """The partner was looked at when the wind searched left the same place: the measured one left from elsewhere."""
    measured = {"reference_measured_wind_speed": 290.0, "partner_measured_wind_speed": 278.0}
    event = replace(result.events[0], attributes=result.events[0].attributes | measured)
    here, there = feet(result.search, event).values()
    assert abs((here.longitude - there.longitude + 180) % 360 - 180) < 5.1 and here.speed == 400
