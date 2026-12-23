"""Real 3DView orbits. Run with CONJUNCTIONS_LIVE=1 and `-m live`."""
import numpy as np
import pytest

from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.orbits import AU_KM, STEP, ThreeDViewOrbits

from .test_api import Conditions


@pytest.mark.live
@pytest.mark.parametrize("body, start, stop", [("JUICE", "2023-04-01", "2023-05-01"),
                                               ("BepiColombo", "2026-11-20", "2026-12-20")])
def test_searching_past_the_edge_of_an_orbit_only_warns(body, start, stop):
    """Speasy asks 3DView for whole days, so a little more than the body's coverage."""
    c = ConjunctionsApi(Conditions(*BUILTIN))
    result = c.find(c.Search(name="edge", reference="Earth", partners=[body], start=start, stop=stop,
                             conditions=[c.radial_alignment()]))
    assert result.failed == () and any(f"{body}: no orbit" in w for w in result.warnings)


@pytest.mark.live
def test_juice_and_earth_on_real_orbits():
    c = ConjunctionsApi(Conditions(*BUILTIN))
    search = c.Search(name="live", reference="JUICE", partners=["Earth"], start="2024-01-01", stop="2024-03-01",
                      conditions=[c.radial_alignment(max=5)])
    assert c.find(search).warnings == ()
    times = np.arange(search.start.timestamp(), search.stop.timestamp(), STEP)
    from_the_sun = np.linalg.norm(ThreeDViewOrbits()("JUICE")(times, "HCI"), axis=1) / AU_KM
    assert 0.5 < from_the_sun.min() <= from_the_sun.max() < 2
