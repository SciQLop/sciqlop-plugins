"""Real 3DView orbits. Run with CONJUNCTIONS_LIVE=1 and `-m live`."""
from datetime import datetime, timezone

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


def _as_epoch(iso):
    return datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp()


@pytest.mark.live
@pytest.mark.parametrize("wind_speed, at_parker, at_solar_orbiter", [
    (324, ("2020-09-27T03:15", "2020-09-27T04:45"), ("2020-10-01T21:34", "2020-10-01T23:04")),
    (491, ("2022-02-25T15:00", "2022-02-25T16:40"), ("2022-02-27T09:00", "2022-02-27T17:00"))],
    ids=["Telloni et al. 2021", "Rivera et al. 2024"])
def test_published_encounters_with_the_same_plasma_are_found(wind_speed, at_parker, at_solar_orbiter):
    """Telloni et al. give 324 km/s; Rivera et al. 45 hours from 13.3 to 127.7 solar radii, so 491 km/s on average.

    https://par.nsf.gov/servlets/purl/10300892 and https://arxiv.org/abs/2409.00267"""
    c = ConjunctionsApi(Conditions(*BUILTIN))
    seen, arrived = (list(map(_as_epoch, times)) for times in (at_parker, at_solar_orbiter))
    day = 86400
    result = c.find(c.Search(name="published", reference="Parker Solar Probe", partners=["Solar Orbiter"],
                             start=datetime.fromtimestamp(seen[0] - 10 * day, timezone.utc),
                             stop=datetime.fromtimestamp(seen[1] + 10 * day, timezone.utc),
                             conditions=[c.same_plasma(max=5, wind_speed=wind_speed)]))
    (event,) = result.events
    partner = [_as_epoch(event.attributes[k].rstrip("Z")) for k in ("partner_start", "partner_stop")]
    assert event.start.timestamp() < seen[1] and event.stop.timestamp() > seen[0]
    assert partner[0] < arrived[1] and partner[1] > arrived[0]


@pytest.mark.live
def test_the_wind_at_parker_is_measured_during_a_published_encounter():
    """Telloni et al. 2021 measured 315 km/s; the hourly data has nothing there."""
    c = ConjunctionsApi(Conditions(*BUILTIN))
    result = c.with_measured_wind(c.find(c.Search(
        name="published", reference="Parker Solar Probe", partners=["Solar Orbiter"], start="2020-09-20", stop="2020-10-05",
        conditions=[c.same_plasma(max=5, wind_speed=300, wind_speed_max=600)])))
    attributes = result.events[0].attributes
    assert attributes["reference_measured_wind_speed"] == pytest.approx(315, rel=0.1)
    assert attributes["reference_measured_wind_instrument"] == "SPAN-i"
