"""Real 3DView orbits. Run with CONJUNCTIONS_LIVE=1 and `-m live`."""
import numpy as np
import pytest

from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.orbits import AU_KM, STEP, ThreeDViewOrbits

from .test_api import Conditions


@pytest.mark.live
def test_juice_and_earth_on_real_orbits():
    c = ConjunctionsApi(Conditions(*BUILTIN))
    search = c.Search(name="live", reference="JUICE", partners=["Earth"], start="2024-01-01", stop="2024-03-01",
                      conditions=[c.radial_alignment(max=5)])
    assert c.find(search).warnings == ()
    times = np.arange(search.start.timestamp(), search.stop.timestamp(), STEP)
    from_the_sun = np.linalg.norm(ThreeDViewOrbits()("JUICE")(times, "HCI"), axis=1) / AU_KM
    assert 0.5 < from_the_sun.min() <= from_the_sun.max() < 2
