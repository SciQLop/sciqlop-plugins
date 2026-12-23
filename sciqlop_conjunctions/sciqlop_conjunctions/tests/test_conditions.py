import numpy as np
import pytest

from sciqlop_conjunctions.conditions import (BUILTIN, DISTANCE, PARKER_CONNECTION, RADIAL_ALIGNMENT, SAME_PLASMA,
                                             WindParams)
from sciqlop_conjunctions.intervals import spans_within
from sciqlop_conjunctions.model import Limit, NoParams
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit

DAY = 86400.0
A, B = CircularOrbit(1.0, 0.0), CircularOrbit(0.5, 1.0)
T = np.arange(0, 3 * 365 * DAY, 600.0)


def spans_of(condition, reference, partner):
    evaluation = condition.evaluate(reference, partner, T, condition.params())
    return spans_within(T, Limit(max=5).margin(evaluation.value)), evaluation


# Expected days: (2 pi - 1) / relative angular speed, shifted by the delay or the spiral, -/+ 5 degrees.
@pytest.mark.parametrize("condition, start, stop", [
    (RADIAL_ALIGNMENT, 165.194, 170.743), (SAME_PLASMA, 168.542, 174.091), (PARKER_CONNECTION, 182.229, 187.778)])
def test_conjunctions_of_circular_orbits_are_where_the_closed_form_says(condition, start, stop):
    spans, _ = spans_of(condition, A, B)
    assert len(spans) == 5
    assert (spans[0].start / DAY, spans[0].stop / DAY) == pytest.approx((start, stop), abs=0.01)


def test_plasma_delay_is_the_travel_time_and_is_negative_inwards():
    e = SAME_PLASMA.evaluate(A, B, T[:10], WindParams(wind_speed=400))
    np.testing.assert_allclose(e.partner_times - T[:10], -0.5 * AU_KM / 400, atol=1)


def test_plasma_is_the_same_seen_from_either_side():
    seen_from_a, evaluation = spans_of(SAME_PLASMA, A, B)
    seen_from_b, _ = spans_of(SAME_PLASMA, B, A)
    at_b = np.interp([seen_from_a[0].start, seen_from_a[0].stop], T, evaluation.partner_times)
    np.testing.assert_allclose(at_b, [seen_from_b[0].start, seen_from_b[0].stop], atol=600)


def test_plasma_follows_a_partner_that_moves_in_and_out():
    def eccentric(times, frame):
        r = AU_KM * (0.5 + 0.3 * np.sin(2 * np.pi * times / (88 * DAY)))
        return CircularOrbit(1.0, 1.0)(times, frame) * (r / AU_KM)[:, None]

    e = SAME_PLASMA.evaluate(A, eccentric, T[:5000], WindParams(wind_speed=300))
    travelled = np.linalg.norm(eccentric(e.partner_times, "HCI"), axis=1) - AU_KM
    np.testing.assert_allclose((e.partner_times - T[:5000]) * 300, travelled, atol=600)


def test_distance_is_in_au():
    e = DISTANCE.evaluate(CircularOrbit(1, 0), CircularOrbit(1, np.pi), T[:3], NoParams())
    np.testing.assert_allclose(e.value, 2, rtol=1e-9)


@pytest.mark.parametrize("c", BUILTIN, ids=lambda c: c.short_name)
def test_missing_positions_give_nan(c):
    def nowhere(times, frame):
        return np.full((len(times), 3), np.nan)

    assert np.isnan(c.evaluate(A, nowhere, T[:5], c.params()).value).all()


@pytest.mark.parametrize("c", BUILTIN, ids=lambda c: c.short_name)
def test_conditions_ask_for_the_inertial_frame(c):
    seen = set()

    def spy(times, frame):
        seen.add(frame)
        return A(times, frame)

    c.evaluate(spy, spy, T[:5], c.params())
    assert seen == {"HCI"}


def test_builtin_ids_limits_and_units():
    assert [(c.id, c.default_limit.max, c.unit) for c in BUILTIN] == [
        ("sciqlop_conjunctions.radial_alignment", 5, "deg"), ("sciqlop_conjunctions.same_plasma", 5, "deg"),
        ("sciqlop_conjunctions.parker_connection", 5, "deg"), ("sciqlop_conjunctions.distance", 0.1, "AU")]


def test_a_gap_only_hides_the_plasma_that_arrives_during_it():
    def with_a_gap(times, frame):
        positions = B(times, frame)
        positions[(times >= 20 * DAY) & (times < 30 * DAY)] = np.nan
        return positions

    e = SAME_PLASMA.evaluate(A, with_a_gap, T, WindParams(wind_speed=400))
    unknown = T[np.isnan(e.value)] / DAY
    delay = 0.5 * AU_KM / 400 / DAY
    assert (unknown.min(), unknown.max()) == pytest.approx((20 + delay, 30 + delay), abs=0.02)
