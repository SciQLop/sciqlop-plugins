import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from pydantic import BaseModel, ValidationError

from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.engine import find, values
from sciqlop_conjunctions.intervals import Span, intersect
from sciqlop_conjunctions.model import (Condition, ConjunctionError, Evaluation, InvalidSearch, Limit, OrbitError,
                                        Search)
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit

START = datetime(2024, 1, 1, tzinfo=timezone.utc)
T0, DAY = START.timestamp(), 86400.0
ORBITS = {"R": CircularOrbit(1, 0, T0), "A": CircularOrbit(0.5, 1, T0), "B": CircularOrbit(0.72, 5.4, T0)}
CONDITIONS = {c.id: c for c in BUILTIN}
RADIAL, PLASMA, PARKER = (f"sciqlop_conjunctions.{n}" for n in ("radial_alignment", "same_plasma", "parker_connection"))


def use(id=RADIAL, max=5.0, **params):
    return {"id": id, "limit": {"max": max}, "params": params}


def search(*conditions, partners=("A",), first_day=0, days=300, **kwargs):
    start = START + timedelta(days=first_day)
    return Search(**{**dict(name="s", reference="R", partners=partners, start=start, stop=START + timedelta(days=days),
                            conditions=conditions or (use(),)), **kwargs})


def run(*args, orbits=ORBITS, conditions=CONDITIONS, now=START, **kwargs):
    return find(search(*args, **kwargs), conditions, orbits.__getitem__, now=now)


def spans(result):
    return [Span(e.start.timestamp(), e.stop.timestamp()) for e in result.events]


def assert_same_spans(got, expected):
    assert len(got) == len(expected) > 0
    np.testing.assert_allclose([(s.start, s.stop) for s in got], [(s.start, s.stop) for s in expected], atol=1)


def day_of(moment):
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    return (moment - START).total_seconds() / DAY


def holed(orbit, first_day, last_day):
    def with_a_hole(times, frame):
        positions = orbit(times, frame)
        positions[(times >= T0 + first_day * DAY) & (times < T0 + last_day * DAY)] = np.nan
        return positions
    return with_a_hole


def broken(body):
    def orbit(times, frame):
        raise OrbitError(body, "server is down")
    return orbit


def test_radial_events_and_attributes():
    event, = run().events
    assert (day_of(event.start), day_of(event.stop)) == pytest.approx((165.194, 170.743), abs=0.01)
    assert event.partners == ("A",)
    closest, when = event.attributes.pop("radial_alignment_closest"), event.attributes.pop("radial_alignment_closest_time")
    assert closest < 0.01 and when.endswith("Z") and day_of(when) == pytest.approx(167.969, abs=0.01)
    assert event.attributes.pop("partner_at_best") == when
    assert event.attributes == {"search": "s", "reference": "R", "partners": "A", "truncated": False, "has_gap": False, "predicted": True}


def test_plasma_events_carry_the_partner_interval():
    event, = run(use(PLASMA, wind_speed=400.0)).events
    delay = -0.5 * AU_KM / 400 / DAY
    assert day_of(event.attributes["partner_start"]) == pytest.approx(day_of(event.start) + delay, abs=2 / DAY)
    assert day_of(event.attributes["partner_stop"]) == pytest.approx(day_of(event.stop) + delay, abs=2 / DAY)
    assert event.attributes["same_plasma_wind_speed"] == 400.0


def test_default_limit_and_params_are_used_and_recorded():
    event, = run({"id": PLASMA}).events
    assert day_of(event.start) == pytest.approx(168.542, abs=0.01)
    assert event.attributes["same_plasma_wind_speed"] == 400.0


def test_any_gives_each_partner_its_own_events():
    both = run(partners=("A", "B"))
    alone = sorted([*run(partners=("A",)).events, *run(partners=("B",)).events], key=lambda e: e.start)
    assert {e.partners for e in alone} == {("A",), ("B",)}
    assert list(both.events) == alone


def test_all_gives_only_the_overlap():
    wide = use(max=60)
    together = run(wide, partners=("A", "B"), match="all")
    assert_same_spans(spans(together), intersect(spans(run(wide, partners=("A",))), spans(run(wide, partners=("B",)))))
    event = together.events[0]
    assert event.partners == ("A", "B") and event.attributes["partners"] == "A, B"
    assert {"A_radial_alignment_closest", "B_radial_alignment_closest", "A_radial_alignment_closest_time"} <= set(event.attributes)


def test_partner_names_in_keys_have_no_space():
    orbits = {"R": ORBITS["R"], "Solar Orbiter": ORBITS["A"]}
    event = run(partners=("Solar Orbiter",), match="all", orbits=orbits).events[0]
    assert "Solar_Orbiter_radial_alignment_closest" in event.attributes


def test_conditions_are_combined_with_and():
    radial, parker = use(max=20), use(PARKER, max=20)
    assert_same_spans(spans(run(radial, parker)), intersect(spans(run(radial)), spans(run(parker))))


def test_merge_gap_then_min_duration():
    orbits = {**ORBITS, "A": holed(ORBITS["A"], 167, 167.5)}
    assert len(run(orbits=orbits).events) == 2
    merged, = run(orbits=orbits, merge_gap=DAY).events
    assert (day_of(merged.start), day_of(merged.stop)) == pytest.approx((165.194, 170.743), abs=0.01)
    assert merged.attributes["has_gap"] is True and merged.attributes["truncated"] is False
    longest, = run(orbits=orbits, min_duration=2 * DAY).events
    assert day_of(longest.start) == pytest.approx(167.5, abs=0.01)
    assert len(run(orbits=orbits, merge_gap=DAY, min_duration=5 * DAY).events) == 1


def test_window_edge_marks_truncated():
    event, = run(first_day=168).events
    assert event.start == START + timedelta(days=168) and event.attributes["truncated"] is True


def test_delayed_event_cut_by_missing_data_still_has_a_partner_interval():
    event = run(use(PLASMA), orbits={**ORBITS, "A": holed(ORBITS["A"], 168, 190)}).events[0]
    assert event.attributes["truncated"] is True
    assert day_of(event.attributes["partner_stop"]) == pytest.approx(168, abs=0.02)


@pytest.mark.parametrize("today, predicted", [(169, True), (170, False), (400, False)])
def test_event_ending_after_the_day_of_the_search_is_predicted(today, predicted):
    event, = run(now=START + timedelta(days=today, hours=6)).events  # stops on day 170, at 17:50
    assert event.attributes["predicted"] is predicted


def test_failed_partner_is_reported_and_others_are_searched():
    result = run(partners=("B", "A"), orbits={**ORBITS, "B": broken("B")})
    assert result.events == run().events
    assert result.failed == ("B",)
    assert any("B" in w and "server is down" in w for w in result.warnings)


def test_failed_reference_or_every_partner_raises():
    with pytest.raises(OrbitError, match="R"):
        run(partners=("A", "B"), orbits={**ORBITS, "R": broken("R")})
    with pytest.raises(OrbitError, match="A"):
        run(orbits={**ORBITS, "A": broken("A")})


def test_all_needs_every_partner():
    with pytest.raises(OrbitError, match="B"):
        run(partners=("A", "B"), match="all", orbits={**ORBITS, "B": broken("B")})


def test_no_orbit_at_all_warns():
    result = run(orbits={**ORBITS, "R": holed(ORBITS["R"], -1, 1000)})
    assert result.events == ()
    assert result.warnings == ("R: no orbit from 2024-01-01 to 2024-10-27",)


def test_missing_stretch_is_reported_once():
    result = run(use(), use(PLASMA), orbits={**ORBITS, "A": holed(ORBITS["A"], 50, 60)})
    assert result.warnings == ("A: no orbit from 2024-02-20 to 2024-02-29",)


def test_complete_orbits_give_no_warning():
    assert run(use(), use(PLASMA), use(PARKER)).warnings == ()


@pytest.mark.parametrize("bad, named", [
    ({"id": "sciqlop_conjunctions.nope"}, "nope"), (use(PLASMA, wnid_speed=3), "wnid_speed"),
    (use(PLASMA, wind_speed=-1), "wind_speed"),
    (use(PLASMA, wind_speed=float("inf")), "wind_speed")])
def test_bad_search_is_refused_before_any_orbit(bad, named):
    def untouched(body):
        raise AssertionError("asked for an orbit")

    with pytest.raises(InvalidSearch, match=named):
        find(search(bad), CONDITIONS, untouched)


def _my_condition(id, evaluate, limit=Limit(max=5)):
    return Condition(id=id, label="", description="", quantity="Angle", unit="deg", default_limit=limit, evaluate=evaluate)


def _with(*extra):
    return {**CONDITIONS, **{c.id: c for c in extra}}


def test_condition_of_another_plugin():
    mine = _my_condition("other.my_angle", CONDITIONS[RADIAL].evaluate)
    event, = run({"id": "other.my_angle"}, conditions=_with(mine)).events
    assert "my_angle_closest" in event.attributes
    assert day_of(event.start) == pytest.approx(165.194, abs=0.01)


def _raises(reference, partner, times, params):
    raise ZeroDivisionError("oops")


@pytest.mark.parametrize("evaluate, said", [
    (_raises, "oops"), (lambda r, p, t, _: Evaluation(np.ones((len(t), 2))), "shape"),
    (lambda r, p, t, _: Evaluation(np.ones(len(t)), np.ones(3)), "shape"), (lambda r, p, t, _: None, "NoneType"),
    (lambda r, p, t, _: Evaluation(np.full(len(t), "a")), "could not convert"),
    (lambda r, p, t, _: Evaluation(np.ones(len(t)), t.astype("datetime64[s]")), "epoch seconds"),
    (lambda r, p, t, _: Evaluation(np.where(t == t[3], -np.inf, 0.0)), "infinite"),
    (lambda r, p, t, _: Evaluation(np.zeros(len(np.add(t, 60, out=t)))), "read-only")])
def test_broken_condition_is_named(evaluate, said):
    mine = _my_condition("other.broken", evaluate)
    with pytest.raises(ConjunctionError, match=f"other.broken.*{said}"):
        run({"id": "other.broken"}, conditions=_with(mine))


def test_two_conditions_with_the_same_short_name_keep_both_values():
    mine = _my_condition("other.radial_alignment", CONDITIONS[RADIAL].evaluate)
    event, = run(use(), {"id": "other.radial_alignment"}, conditions=_with(mine)).events
    assert {"sciqlop_conjunctions_radial_alignment_closest", "other_radial_alignment_closest"} <= set(event.attributes)


def test_two_delayed_conditions_keep_both_partner_intervals():
    mine = _my_condition("other.late", lambda r, p, t, _: Evaluation(np.zeros(len(t)), t + 60))
    event, = run(use(PLASMA), {"id": "other.late"}, conditions=_with(mine)).events
    assert {"same_plasma_partner_start", "late_partner_start"} <= set(event.attributes)


def test_ten_years_of_one_pair_stay_fast():
    before = time.perf_counter()
    assert len(run(days=3650).events) == 18
    assert time.perf_counter() - before < 5


def test_values_gives_each_number_against_time():
    s = search(use(), use(PLASMA), partners=("A", "B"), days=10)
    numbers, warnings = values(s, CONDITIONS, ORBITS.__getitem__)
    assert warnings == ()
    assert {p: set(n) for p, n in numbers.items()} == {"A": {RADIAL, PLASMA}, "B": {RADIAL, PLASMA}}
    times, angle = numbers["A"][RADIAL]
    assert len(times) == 10 * 144 + 1 and times[0] == T0 and times[-1] == T0 + 10 * DAY
    c = CONDITIONS[RADIAL]
    np.testing.assert_array_equal(angle, c.evaluate(ORBITS["R"], ORBITS["A"], times, c.params()).value)


def test_condition_may_return_lists():
    mine = _my_condition("other.lists", lambda r, p, t, _: Evaluation([1] * len(t), list(t + 60)))
    event, = run({"id": "other.lists"}, conditions=_with(mine), days=1).events
    assert event.attributes["lists_closest"] == 1.0
    assert day_of(event.attributes["partner_start"]) == pytest.approx(60 / DAY)


def test_unknown_partner_times_leave_the_partner_interval_out():
    mine = _my_condition("other.lost", lambda r, p, t, _: Evaluation(np.zeros(len(t)), np.full(len(t), np.nan)))
    event, = run({"id": "other.lost"}, conditions=_with(mine), days=1).events
    assert "partner_start" not in event.attributes


@pytest.mark.parametrize("condition", [RADIAL, PLASMA, PARKER, "sciqlop_conjunctions.longitude_difference",
                                       "sciqlop_conjunctions.latitude_difference"])
def test_the_sun_has_no_direction(condition):
    orbits = {**ORBITS, "Sun": lambda times, frame: np.zeros((len(times), 3))}
    for pair in (dict(partners=("Sun",)), dict(reference="Sun")):
        with pytest.raises(InvalidSearch, match="Sun"):
            run(use(condition), orbits=orbits, **pair)


@pytest.mark.parametrize("match", ["any", "all"])
def test_values_of_the_other_partners_survive_a_failed_one(match):
    s = search(partners=("B", "A"), days=10, match=match)
    numbers, warnings = values(s, CONDITIONS, {**ORBITS, "B": broken("B")}.__getitem__)
    assert set(numbers) == {"A"}
    assert len(warnings) == 1 and "B" in warnings[0] and "server is down" in warnings[0]


def test_values_warn_about_missing_orbits_and_need_one_partner():
    _, warnings = values(search(days=30), CONDITIONS, {**ORBITS, "A": holed(ORBITS["A"], 10, 20)}.__getitem__)
    assert warnings == ("A: no orbit from 2024-01-11 to 2024-01-20",)
    with pytest.raises(OrbitError, match="A"):
        values(search(), CONDITIONS, {**ORBITS, "A": broken("A")}.__getitem__)


def test_a_wind_slower_than_the_partner_is_refused():
    def outward(times, frame):  # 30 km/s away from the Sun
        return np.stack([0.5 * AU_KM + 30 * times, 0 * times, 0 * times], axis=-1)
    with pytest.raises(InvalidSearch, match="wind speed.*4 km/s"):
        run(use(PLASMA, wind_speed=4), orbits={**ORBITS, "A": outward}, days=10)
    assert run(use(PLASMA, wind_speed=400), orbits={**ORBITS, "A": outward}, days=10).warnings == ()


def test_unknown_partner_times_inside_an_event_are_a_gap():
    mine = _my_condition("other.lost", lambda r, p, t, _: Evaluation(np.zeros(len(t)), np.where(t == t[5], np.nan, t)))
    event, = run({"id": "other.lost"}, conditions=_with(mine), days=1).events
    assert event.attributes["has_gap"] is True


def test_a_wind_speed_range_finds_what_any_speed_finds():
    slow, = spans(run(use(PARKER, wind_speed=300)))
    fast, = spans(run(use(PARKER, wind_speed=600)))
    event, = run(use(PARKER, wind_speed=300, wind_speed_max=600)).events
    assert (day_of(event.start), day_of(event.stop)) == pytest.approx(
        ((fast.start - T0) / DAY, (slow.stop - T0) / DAY), abs=0.01)
    a = event.attributes
    assert (a["parker_connection_wind_speed"], a["parker_connection_wind_speed_max"]) == (300, 600)
    assert a["parker_connection_whole_range"] is False
    assert (a["parker_connection_start_wind_speed"], a["parker_connection_stop_wind_speed"]) == pytest.approx((600, 300))


def test_whole_range_is_true_when_every_speed_agrees_at_some_time():
    event, = run(use(PLASMA, wind_speed=390, wind_speed_max=410)).events
    assert event.attributes["same_plasma_whole_range"] is True


def test_one_wind_speed_adds_no_range_attribute():
    event, = run(use(PLASMA)).events
    assert not [k for k in event.attributes if "range" in k or "wind_speed_max" in k or "start_wind" in k]


@pytest.mark.parametrize("limit, expected", [({"max": 5}, 1.0), ({"min": 0}, 3.0)])
def test_the_most_favourable_variant_depends_on_the_limit(limit, expected):
    class Offset(BaseModel):
        offset: float = 0
    mine = Condition(id="other.offset", label="", description="", quantity="", unit="", default_limit=Limit(max=5),
                     evaluate=lambda r, p, t, params: Evaluation(np.full(len(t), params.offset)), params=Offset,
                     variants=lambda params, count: [Offset(offset=o) for o in (1, 2, 3)])
    event, = run({"id": "other.offset", "limit": limit}, conditions=_with(mine), days=1).events
    assert event.attributes["offset_closest"] == event.attributes["offset_start_offset"] == expected


def test_the_result_keeps_the_curves():
    result = run(use(), use(PLASMA), partners=("A", "B"), days=10)
    times, angles = result.curves["B"][PLASMA]
    assert set(result.curves) == {"A", "B"} and set(result.curves["A"]) == {RADIAL, PLASMA}
    assert times.shape == angles.shape == (10 * 144 + 1,)
    assert "curves" not in repr(result)


def test_renaming_a_result_renames_its_events():
    renamed = run().renamed("better")
    assert renamed.search.name == "better" and renamed.events[0].attributes["search"] == "better"
    with pytest.raises(ValidationError, match="'/'"):
        run().renamed("a/b")


@pytest.mark.parametrize("radius, limit", [(5.2, 2.0), (5.2, 1.0), (0.3, 0.3)])
def test_a_wide_speed_range_with_a_small_limit_is_not_split(radius, limit):
    orbits = {"R": CircularOrbit(1, 0, T0), "A": CircularOrbit(radius, 1, T0)}

    def events(**speeds):
        return spans(run(use(PARKER, max=limit, **speeds), orbits=orbits, days=450))
    wide = events(wind_speed=300, wind_speed_max=600)
    for speed in (300, 587, 451, 600):
        for alone in events(wind_speed=speed):
            assert any(w.start - 700 <= alone.start and alone.stop <= w.stop + 700 for w in wide)
    assert len(wide) <= len(events(wind_speed=300)) + 1


def test_too_many_speeds_to_try_is_a_warning():
    result = run(use(PARKER, max=0.001, wind_speed=300, wind_speed_max=600), days=20)
    assert any("wind_speed" in w and "split" in w for w in result.warnings)


def test_an_unknown_speed_does_not_count_as_no():
    known = run(use(PLASMA, wind_speed=300, wind_speed_max=600)).events[0]
    end = day_of(known.stop) - 2.5  # the partner's orbit ends while only the fast wind has a known arrival
    orbits = {**ORBITS, "A": holed(ORBITS["A"], end, 1000)}
    event, = run(use(PLASMA, wind_speed=300, wind_speed_max=600), orbits=orbits).events
    assert event.stop < known.stop and event.attributes["truncated"] is True


def test_closest_is_the_smallest_value_even_with_a_lower_bound():
    plain, = run(use(RADIAL)).events
    banded, = run({"id": RADIAL, "limit": {"min": 0, "max": 5}}).events
    assert banded.attributes["radial_alignment_closest"] == plain.attributes["radial_alignment_closest"]
    speeds = dict(wind_speed=300, wind_speed_max=600)
    plain, = run(use(PARKER, **speeds)).events
    banded, = run({"id": PARKER, "limit": {"min": 0, "max": 5}, "params": speeds}).events
    assert banded.attributes["parker_connection_closest"] == pytest.approx(plain.attributes["parker_connection_closest"], abs=0.01)


def test_failing_variants_name_the_condition():
    mine = Condition(id="other.mine", label="", description="", quantity="", unit="", default_limit=Limit(max=5),
                     evaluate=lambda r, p, t, params: Evaluation(t), variants=lambda params, count: 1 / 0)
    with pytest.raises(ConjunctionError, match="other.mine"):
        run({"id": "other.mine"}, conditions=_with(mine))


def test_the_variant_needed_at_an_edge_is_one_that_works():
    from pydantic import BaseModel

    class P(BaseModel):
        p: float = 0.0
    late = T0 + 21 * 60  # between two samples: the edge is interpolated nearer to the one outside
    mine = Condition(id="other.mine", label="", description="", quantity="", unit="", default_limit=Limit(max=5), params=P,
                     evaluate=lambda r, p, t, params: Evaluation(np.where(t >= late, 2.0, 6.0) if params.p else np.full(len(t), 6.0)),
                     variants=lambda params, count: [P(p=0.0), P(p=1.0)])
    event, = run({"id": "other.mine"}, conditions=_with(mine), days=1).events
    assert event.attributes["mine_start_p"] == 1.0


def test_a_wide_speed_range_on_opposite_sides_is_not_split():
    orbits = {"R": CircularOrbit(1, 0, T0), "A": CircularOrbit(5.2, 1, T0)}

    def events(**speeds):
        return spans(run({"id": PARKER, "limit": {"min": 178}, "params": speeds}, orbits=orbits, days=450))
    wide = events(wind_speed=300, wind_speed_max=600)
    assert len(wide) <= len(events(wind_speed=300)) + 1


def test_a_partner_whose_name_starts_like_another_keeps_its_own_times():
    from sciqlop_conjunctions.engine import partner_interval
    from sciqlop_conjunctions.model import Event
    day = lambda d: datetime(2024, 1, d, tzinfo=timezone.utc)
    event = Event(day(1), day(2), ("Mars Express", "Mars"), {
        "Mars_Express_partner_start": day(3).isoformat(), "Mars_Express_partner_stop": day(4).isoformat(),
        "Mars_partner_start": day(5).isoformat(), "Mars_partner_stop": day(6).isoformat()})
    assert partner_interval(event, "Mars_") == (day(5).timestamp(), day(6).timestamp())
    assert partner_interval(event, "Mars_Express_") == (day(3).timestamp(), day(4).timestamp())
