from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from sciqlop_conjunctions import engine
from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.conditions import WindParams
from sciqlop_conjunctions.model import Limit, Search
from sciqlop_conjunctions.orbits import CircularOrbit
from sciqlop_conjunctions.presentation import (closest_approaches, columns, default_name, duration, explain, limit_text,
                                               number, rows, summary)

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
ORBITS = {"R": CircularOrbit(1, 0, T0), "A": CircularOrbit(0.5, 1, T0), "B": CircularOrbit(0.72, 5.4, T0)}
CONDITIONS = {c.id: c for c in BUILTIN}


def find(*uses, partners=("A",), stop="2024-12-01", **kwargs):
    conditions = [{"id": f"sciqlop_conjunctions.{name}", "params": params} for name, params in uses]
    search = Search(name="s", reference="R", partners=partners, start="2024-01-01", stop=stop, conditions=conditions, **kwargs)
    return engine.find(search, CONDITIONS, ORBITS.__getitem__, now=datetime(2024, 7, 1, tzinfo=timezone.utc))


RADIAL, PARKER = ("radial_alignment", {}), ("parker_connection", {})


def test_default_name_says_what_was_searched():
    assert default_name(find(RADIAL).search, CONDITIONS) == "R with A - radially aligned"
    both = find(RADIAL, PARKER, partners=("A", "B")).search
    assert default_name(both, CONDITIONS) == "R with A, B - radially aligned, magnetically connected"
    many = both.model_copy(update={"partners": ("A", "B", "C", "D/E")})
    assert default_name(many, CONDITIONS) == "R with 4 others - radially aligned, magnetically connected"
    assert "/" not in default_name(both.model_copy(update={"partners": ("D/E",)}), CONDITIONS)


@pytest.mark.parametrize("seconds, text", [(90, "1.5 min"), (3 * 3600, "3.0 h"), (47 * 3600, "47.0 h"), (5.55 * 86400, "5.5 d")])
def test_durations_use_the_unit_that_reads_best(seconds, text):
    assert duration(seconds) == text


@pytest.mark.parametrize("limit, text", [
    (Limit(max=5), "at most 5 deg"), (Limit(min=175), "at least 175 deg"), (Limit(min=1, max=2.5), "from 1 to 2.5 deg")])
def test_limits_read_as_words(limit, text):
    assert limit_text(limit, "deg") == text


def test_a_row_per_event_with_the_closest_values():
    result = find(RADIAL)
    assert [c.title for c in columns(result, CONDITIONS)] == ["Start (UTC)", "Stop (UTC)", "Duration", "Partner", "Smallest angle (deg)", "Notes"]
    row, = rows(result, CONDITIONS)
    assert [cell.text for cell in row][:4] == ["2024-06-11 10:04", "2024-06-22 12:25", "11.1 d", "A"]
    assert float(row[4].text.strip("< ")) < 0.01
    assert row[4].key == result.events[0].attributes["radial_alignment_closest"]
    assert row[2].key == pytest.approx(11.098 * 86400, abs=100)


def test_the_wind_speed_an_event_needs_has_its_column():
    result = find(("parker_connection", {"wind_speed": 300, "wind_speed_max": 600}))
    titles = [c.title for c in columns(result, CONDITIONS)]
    assert titles[4:6] == ["Smallest angle (deg)", "Solar wind speed needed, start to stop (km/s)"]
    assert rows(result, CONDITIONS)[0][5].text == "600 to 300"


def test_several_conditions_with_the_same_quantity_are_told_apart():
    titles = [c.title for c in columns(find(RADIAL, PARKER), CONDITIONS)]
    assert titles[4:6] == ["Radially aligned: smallest angle (deg)", "Magnetically connected: smallest angle (deg)"]


def test_all_partners_at_once_show_one_value_each():
    result = find(("distance", {}), partners=("A", "B"), match="all").search
    result = engine.find(result.model_copy(update={"conditions": (result.conditions[0].model_copy(update={"limit": Limit(max=3)}),)}),
                         CONDITIONS, ORBITS.__getitem__)
    row = rows(result, CONDITIONS)[0]
    assert row[3].text == "A, B" and len(row[4].text.split(" / ")) == 2


def test_notes_say_what_to_be_careful_about():
    cut, = rows(find(RADIAL, stop="2024-06-16"), CONDITIONS)
    assert cut[-1].text == "cut by the period or missing data"
    future, = rows(find(RADIAL), CONDITIONS)
    assert future[-1].text == ""
    later = find(RADIAL, partners=("B",), stop="2026-12-01")
    assert "prediction" in rows(later, CONDITIONS)[-1][-1].text


@pytest.mark.parametrize("value, text", [(2.7e-5, "< 0.001"), (0.0, "0"), (3.14159, "3.14"), (-0.5, "-0.5")])
def test_tiny_numbers_are_not_shown_with_false_precision(value, text):
    assert number(value) == text


def test_summary_counts_events():
    assert summary(find(RADIAL)) == "1 event"
    assert summary(find(RADIAL, stop="2024-02-01")) == "No event"


def test_finding_nothing_says_how_close_it_got():
    line, = closest_approaches(find(RADIAL, stop="2024-06-01"), CONDITIONS)
    assert line.startswith("Closest to A: angle ") and line.endswith("deg on 2024-06-01, the limit is at most 10 deg")
    assert closest_approaches(find(RADIAL), CONDITIONS) == []


def test_validation_errors_read_without_pydantic():
    with pytest.raises(ValidationError) as e:
        WindParams(wind_speed="fast", wind_speed_max=-1)
    text = explain(e.value, WindParams)
    assert "Solar wind speed: " in text and "Wind speed up to: " in text and "pydantic" not in text and "Value error" not in text


def test_nothing_found_although_each_condition_holds_at_times():
    lines = closest_approaches(find(RADIAL, min_duration=400 * 86400), CONDITIONS)
    assert len(lines) == 1 and "long enough" in lines[0] and "limit is" not in lines[0]


def test_numbers_and_other_values_have_a_text():
    from sciqlop_conjunctions.presentation import number
    assert (number(0.0001), number(3.14159), number("fast"), number(True)) == ("< 0.001", "3.14", "fast", "True")


def measured(result, fraction=1.0):
    from dataclasses import replace
    events = tuple(replace(e, attributes=e.attributes | {
        "reference_measured_wind_speed": 401.2, "reference_measured_fraction": 1.0, "partner_measured_fraction": fraction}
        | ({"partner_measured_wind_speed": 350.0} if fraction else {})) for e in result.events)
    return replace(result, events=events)


def test_measured_wind_has_its_columns():
    result = measured(find(RADIAL))
    titles = [c.title for c in columns(result, CONDITIONS)]
    assert titles[-2] == "Measured wind (km/s)"
    row = [cell.text for cell in rows(result, CONDITIONS)[0]]
    assert row[-2] == "401 / 350"


def test_little_or_no_measured_wind_is_said():
    assert [c.text for c in rows(measured(find(RADIAL), 0), CONDITIONS)[0]][-2] == "401 / none"
    assert [c.text for c in rows(measured(find(RADIAL), 0.25), CONDITIONS)[0]][-2] == "401 / 350 (25%)"


def test_the_angle_with_the_measured_wind_is_shown_and_disagreement_is_noted():
    from dataclasses import replace
    result = find(("parker_connection", {"wind_speed": 300, "wind_speed_max": 600}))
    result = replace(result, events=tuple(replace(e, attributes=e.attributes | {
        "parker_connection_with_measured_wind": 7.5, "parker_connection_measured_wind_agrees": False}) for e in result.events[:1]))
    titles = [c.title for c in columns(result, CONDITIONS)]
    row = [c.text for c in rows(result, CONDITIONS)[0]]
    assert row[titles.index("Angle with the measured wind (deg)")] == "7.5"
    assert "does not hold with the measured wind" in row[-1]


def test_an_event_that_any_wind_speed_gives_is_noted():
    result = find(("parker_connection", {"wind_speed": 390, "wind_speed_max": 410}))
    assert "any speed of the range" in rows(result, CONDITIONS)[0][-1].text


def test_a_delayed_event_can_be_looked_at_from_both_places():
    from sciqlop_conjunctions.presentation import moments
    result = find(("same_plasma", {}), partners=("A",))
    here, there = moments(result.search, result.events[0])
    assert here.body == "R" and (here.start, here.stop) == (result.events[0].start, result.events[0].stop)
    assert there.body == "A" and there.start != here.start and there.start.isoformat().startswith(
        result.events[0].attributes["partner_start"][:19])
    alone, = moments(find(RADIAL).search, find(RADIAL).events[0])
    assert alone.body == "R"


def test_numbers_have_the_digits_an_orbit_deserves():
    from sciqlop_conjunctions.presentation import number
    assert [number(v) for v in (0.012345, 4.5678, 45.678, 438.71, 1234.5, 0.0)] == ["0.0123", "4.57", "45.7", "439", "1234", "0"]


def test_titles_say_which_value_of_the_event_is_shown():
    from sciqlop_conjunctions.engine import find as engine_find
    search = find(RADIAL).search
    opposite = search.model_copy(update={"conditions": (search.conditions[0].model_copy(update={"limit": Limit(min=175)}),)})
    titles = [c.title for c in columns(engine_find(opposite, CONDITIONS, ORBITS.__getitem__), CONDITIONS)]
    assert "Largest angle (deg)" in titles


def test_wind_measured_at_one_place_only_is_noted():
    from dataclasses import replace
    result = find(PARKER)
    event = replace(result.events[0], attributes=result.events[0].attributes | {
        "parker_connection_with_measured_wind": 1.0, "parker_connection_measured_wind_agrees": True, "wind_measured_at": "R"})
    assert "wind measured at R only" in rows(replace(result, events=(event,)), CONDITIONS)[0][-1].text


def test_a_small_negative_number_keeps_its_sign():
    from sciqlop_conjunctions.presentation import number
    assert number(-0.0001) == "> -0.001"


def test_the_instrument_that_measured_the_wind_is_shown():
    from dataclasses import replace

    def shown(fraction):
        result = measured(find(RADIAL), fraction)
        return rows(replace(result, events=tuple(replace(e, attributes=e.attributes | {
            "partner_measured_wind_instrument": "SPAN-i"}) for e in result.events)), CONDITIONS)[0][-2].text
    assert shown(1.0) == "401 / 350 (SPAN-i)" and shown(0.25) == "401 / 350 (SPAN-i, 25%)"


def test_the_distances_to_the_sun_are_shown():
    from sciqlop_conjunctions.places import with_places
    result = with_places(find(RADIAL, partners=("A",)), ORBITS.__getitem__)
    titles = [c.title for c in columns(result, CONDITIONS)]
    cell = rows(result, CONDITIONS)[0][titles.index("Distances (AU)")]
    a = result.events[0].attributes
    assert cell.text == f"{a['reference_distance_au']:.2f} / {a['partner_distance_au']:.2f}"
    assert not any("Distance to the Sun" in c.title for c in columns(find(RADIAL), CONDITIONS))


def with_wind(agrees, angle=17.7):
    from dataclasses import replace
    result = find(PARKER)
    return replace(result, events=tuple(replace(e, attributes=e.attributes | {
        "parker_connection_with_measured_wind": angle, "parker_connection_measured_wind_agrees": agrees}) for e in result.events))


@pytest.mark.parametrize("agrees, warned", [(True, False), (False, True)])
def test_an_angle_that_no_longer_holds_is_a_warning(agrees, warned):
    result = with_wind(agrees)
    titles = [c.title for c in columns(result, CONDITIONS)]
    cell = rows(result, CONDITIONS)[0][titles.index("Angle with the measured wind (deg)")]
    assert cell.text == "17.7" and bool(cell.warning) is warned
    assert not any(c.warning for c in rows(find(PARKER), CONDITIONS)[0])


def test_the_notes_of_an_event_make_a_sentence():
    from sciqlop_conjunctions.presentation import about
    event = find(RADIAL).events[0]
    best = datetime.fromisoformat(event.attributes["radial_alignment_closest_time"])
    assert about(event) == f"Best match on {best:%Y-%m-%d} at {best:%H:%M} UTC."


def test_the_separation_is_told_in_longitude_and_latitude():
    from sciqlop_conjunctions.places import Place
    from sciqlop_conjunctions.presentation import separations
    here = Place("Earth", 0, 359.0, -1.0, 1.0)
    assert separations([here, Place("Solar Orbiter", 0, 2.5, 3.0, 0.5)]) == "Seen from the Sun, Solar Orbiter is 3.5° ahead and 4.0° north of Earth."
    assert separations([here, Place("ACE", 0, 358.96, -1.0, 1.0), Place("Stereo-A", 0, 300.0, -3.0, 1.0)]) == (
        "Seen from the Sun, ACE is 0.0° behind and 0.0° north of Earth; Stereo-A is 59.0° behind and 2.0° south of Earth.")
    assert separations([]) == separations([here]) == separations([Place("Sun", 0, 0, 0, 0), here]) == ""


def test_what_does_not_hold_ends_the_sentence_about_an_event():
    from sciqlop_conjunctions.presentation import about
    assert about(with_wind(False).events[0]).endswith(" UTC. Does not hold with the measured wind; prediction.")


def test_a_search_during_a_catalog_says_so():
    from sciqlop_conjunctions.presentation import default_name, search_text
    result = find(RADIAL, during="Catalogs (cocat-rs)//My catalogues//CMEs")
    assert search_text(result.search, CONDITIONS).endswith(": radially aligned, during CMEs")
    assert default_name(result.search, CONDITIONS).endswith(" - radially aligned, during CMEs")
    from dataclasses import replace
    line, = closest_approaches(replace(result, events=()), CONDITIONS)
    assert line.endswith("holds at times, but never during an event of CMEs")


def test_events_can_be_picked_by_what_they_have_in_common():
    from sciqlop_conjunctions.model import Event
    from sciqlop_conjunctions.presentation import picks
    when = datetime(2024, 1, 1, tzinfo=timezone.utc)
    usual = {"truncated": False, "has_gap": False, "predicted": False}

    def event(partner, **attributes):
        return Event(when, when, (partner,), {**usual, **attributes})
    agrees, whole = "same_plasma_measured_wind_agrees", "same_plasma_whole_range"
    events = (event("A", **{agrees: True, whole: False}), event("B", **{agrees: False, whole: True}), event("B", truncated=True),
              event("A", predicted=True, **{agrees: True, whole: False}))
    assert picks(events) == [("With A", (0, 3)), ("With B", (1, 2)), ("Those that hold with the measured wind", (0, 3)),
                             ("Those that hold for any speed of the range", (1,)), ("Those that are not cut", (0, 1, 3)),
                             ("Those that are not a prediction", (0, 1, 2))]
    assert picks(events[:1]) == [] == picks((event("A"), event("A"))), "they would change nothing"


@pytest.mark.parametrize("text, copied", [
    ("=HYPERLINK(1)", "'=HYPERLINK(1)"), ("@x", "'@x"), ("+1+cmd", "'+1+cmd"), ("-1+cmd|x", "'-1+cmd|x"), ("a\tb\nc", "a b c"),
    ('"=1+1"', "'\"=1+1\""), ('"open', "'\"open"), ("' =1+1", "'' =1+1"), ('say "hi"', 'say "hi"'),
    ("-5.2", "-5.2"), ("-5.2 / 3", "-5.2 / 3"), ("-1e-05 to -3", "-1e-05 to -3"), ("< 0.001", "< 0.001"), ("2024-01-01 10:00", "2024-01-01 10:00")])
def test_a_copied_cell_is_never_a_formula_nor_several_cells(text, copied):
    from sciqlop_conjunctions.presentation import Cell, as_text
    assert as_text(["t"], [[Cell(text, 0)]]) == f"t\n{copied}"


def test_a_partner_without_any_orbit_is_not_hidden_among_the_notes():
    from dataclasses import replace
    from sciqlop_conjunctions.presentation import notes
    result = find(RADIAL, partners=("A", "B"))
    unknown = {"B": {id: (times, numbers * float("nan")) for id, (times, numbers) in result.curves["B"].items()}}
    result = replace(result, curves=result.curves | unknown, warnings=("R: no orbit in 2020", "B: no orbit from 2024 to 2025"))
    assert notes(result, CONDITIONS) == (["B: no orbit from 2024 to 2025"], ["R: no orbit in 2020"])
