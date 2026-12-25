import logging
from functools import partial

import numpy as np
import pytest

from sciqlop_conjunctions import api as api_module
from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.conditions import RADIAL_ALIGNMENT
from sciqlop_conjunctions.model import Cancelled, Condition, ConditionUse, InvalidSearch, Limit
from sciqlop_conjunctions.orbits import CHUNK, CircularOrbit, ThreeDViewOrbits

EPOCH = 1704067200.0  # 2024-01-01
ORBITS = {"R": CircularOrbit(1, 0, EPOCH), "A": CircularOrbit(0.5, 1, EPOCH)}


class Conditions:
    """Stands in for the extension point, as far as reading goes."""

    def __init__(self, *conditions):
        self._conditions = conditions

    def list(self):
        return list(self._conditions)


@pytest.fixture
def c():
    return ConjunctionsApi(Conditions(*BUILTIN))


def search(c, stop="2024-10-27", **kwargs):
    return c.Search(**{**dict(name="s", reference="R", partners=["A"], start="2024-01-01", stop=stop,
                              conditions=[c.radial_alignment(max=5)]), **kwargs})


def test_short_names_build_condition_uses(c):
    assert c.radial_alignment(max=5) == ConditionUse(id="sciqlop_conjunctions.radial_alignment", limit=Limit(max=5))
    assert c.same_plasma(wind_speed=350) == ConditionUse(id="sciqlop_conjunctions.same_plasma", params={"wind_speed": 350})
    assert c.condition("sciqlop_conjunctions.distance", min=1, max=2).limit == Limit(min=1, max=2)
    assert {"radial_alignment", "same_plasma", "find"} <= set(dir(c))


def _twin():
    return Condition(id="other.radial_alignment", label="", description="", quantity="", unit="",
                     default_limit=Limit(max=1), evaluate=RADIAL_ALIGNMENT.evaluate)


def test_unknown_and_ambiguous_names(c):
    with pytest.raises(InvalidSearch, match="nope.*radial_alignment"):
        c.condition("nope")
    assert not hasattr(c, "nope")
    both = ConjunctionsApi(Conditions(*BUILTIN, _twin()))
    with pytest.raises(InvalidSearch, match="other.radial_alignment"):
        both.condition("radial_alignment")
    assert both.condition("other.radial_alignment").id == "other.radial_alignment"


def test_find_runs_end_to_end_on_mock_orbits(c):
    result = c.find(search(c), orbits=ORBITS)
    assert [e.partners for e in result.events] == [("A",)]
    assert result.events[0].start.strftime("%Y-%m-%d") == "2024-06-14"


def test_missing_mock_orbit_is_named(c):
    with pytest.raises(InvalidSearch, match="A"):
        c.find(search(c), orbits={"R": ORBITS["R"]})


@pytest.fixture
def server(monkeypatch):
    """3DView, serving the mock orbits every `step` seconds."""
    calls = []

    def fetch(body, start, stop, frame):
        calls.append(body)
        times = np.arange(start, stop, fetch.step)
        return times, ORBITS[body](times, frame)

    fetch.step, fetch.calls = 600.0, calls
    coverage = {body: (0.0, 1000 * CHUNK) for body in ORBITS}
    monkeypatch.setattr(api_module, "ThreeDViewOrbits", partial(ThreeDViewOrbits, fetch, coverage))
    return fetch


def test_3dview_orbits_give_the_same_events_as_the_mocks(c, server):
    got, expected = c.find(search(c)).events[0], c.find(search(c), orbits=ORBITS).events[0]
    assert abs((got.start - expected.start).total_seconds()) < 5 and abs((got.stop - expected.stop).total_seconds()) < 5


def test_progress_is_monotonic_and_ends_at_one(c, server):
    seen = []
    c.find(search(c, conditions=[c.radial_alignment(), c.same_plasma()]), progress=seen.append)
    assert len(seen) > 5 and seen == sorted(seen) and 0 < seen[0] < 0.2 and seen[-1] == 1
    assert sum(s == 1 for s in seen) == 1


def test_cancel_stops_the_search(c, server):
    with pytest.raises(Cancelled):
        c.find(search(c), cancel=lambda: len(server.calls) >= 1)
    assert len(server.calls) == 1


def test_warnings_are_logged_and_include_coarse_orbits(c, server, caplog):
    server.step = 4 * 3600.0
    with caplog.at_level(logging.WARNING):
        result = c.find(search(c, stop="2024-02-01"))
    assert any("4 h" in w for w in result.warnings)
    assert all(w in caplog.text for w in result.warnings)


def test_values_are_speasy_variables(c):
    v = c.values(search(c, stop="2024-01-02"), orbits=ORBITS)["A"]["sciqlop_conjunctions.radial_alignment"]
    assert v.shape == (145, 1) and v.unit == "deg" and v.name == "Angle"
    assert v.time[0] == np.datetime64("2024-01-01T00:00:00")
    assert v.values[0, 0] == pytest.approx(np.degrees(1))


def test_values_log_coarse_orbits(c, server, caplog):
    server.step = 4 * 3600.0
    with caplog.at_level(logging.WARNING):
        c.values(search(c, stop="2024-02-01"))
    assert "4 h" in caplog.text


def test_cancel_also_stops_the_calculation(c):
    asked = []

    def orbit(times, frame):
        asked.append(1)
        return ORBITS["A"](times, frame)
    with pytest.raises(Cancelled):
        wide = search(c).model_copy(update={"conditions": (c.same_plasma(wind_speed=300, wind_speed_max=600),)})
        c.find(wide, orbits={**ORBITS, "A": orbit}, cancel=lambda: len(asked) >= 3)
    assert len(asked) == 3


def test_measured_wind_warnings_are_logged(c, caplog):
    with caplog.at_level(logging.WARNING):
        result = c.with_measured_wind(c.find(search(c), orbits=ORBITS), orbits=ORBITS)
    assert result.warnings and all(w in caplog.text for w in result.warnings)


def test_events_say_how_far_from_the_sun_the_spacecraft_are():
    c = ConjunctionsApi(Conditions(*BUILTIN))
    orbits = {"R": CircularOrbit(1, 0), "A": CircularOrbit(0.5, 1)}
    result = c.find(c.Search(name="s", reference="R", partners=["A"], start="2024-01-01", stop="2024-12-01",
                             conditions=[c.radial_alignment()]), orbits=orbits)
    assert result.events[0].attributes["partner_distance_au"] == pytest.approx(0.5)


def test_a_period_no_computer_could_search_is_refused_at_once(c):
    with pytest.raises(InvalidSearch, match="longer than 200 years"):
        c.find(search(c, stop="9000-01-01"), orbits=ORBITS)
    with pytest.raises(InvalidSearch, match="longer than 200 years"):
        c.values(search(c, stop="2300-01-01"), orbits=ORBITS)
