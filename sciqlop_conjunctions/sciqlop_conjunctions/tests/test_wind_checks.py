"""Whether two winds that seem to have the same source also look alike where they were measured."""
from dataclasses import replace

import numpy as np
import pytest

from sciqlop_conjunctions import engine, wind_checks
from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.cme import Cme
from sciqlop_conjunctions.model import Cancelled, Search
from sciqlop_conjunctions.places import with_places
from sciqlop_conjunctions.presentation import about, columns, picks, rows
from sciqlop_conjunctions.same_source import SAME_SOURCE

from .test_conditions import DAY, at
from .test_same_source import CONDITIONS

HOUR = 3600.0
START = 1704067200.0  # 2024-01-01
ORBITS = {"Parker Solar Probe": at(0.1, 0), "Solar Orbiter": at(1.0, 10), "Stereo-A": at(0.96, 11)}
KEY = "same_source"
USUAL = {("PSP", "BR"): 100.0, ("PSP", "ProtonSpeed"): 300.0, ("PSP", "protonDensity"): 1000.0,
         ("SOLO", "BR"): 1.0, ("SOLO", "ProtonSpeed"): 400.0, ("SOLO", "protonDensity"): 8.0}  # flux ratio 0.94, gain 100 km/s


def found(partners=("Solar Orbiter",), **kwargs):
    search = Search(name="s", reference="Parker Solar Probe", partners=partners, start="2024-01-01", stop="2024-01-03",
                    conditions=[{"id": SAME_SOURCE.id}], **kwargs)
    return with_places(engine.find(search, CONDITIONS, ORBITS.__getitem__), ORBITS.__getitem__)


class Wind:
    """Constant, unless something else is given for a product: a number, or a function of the time."""

    def __init__(self, **changed):
        self.values = USUAL | {tuple(name.split("__")): value for name, value in changed.items()}
        self.asked = []

    def __call__(self, product, start, stop):
        self.asked.append(product)
        dataset, variable = product.split("/")
        value = self.values.get((dataset.split("_")[0], variable))
        if isinstance(value, Exception):
            raise value
        if value is None:
            return None
        times = np.arange(start // HOUR * HOUR, stop, HOUR) + HOUR / 2
        return times, np.broadcast_to(value(times) if callable(value) else value, len(times)).astype(float)[:, None]


def checked(wind=None, result=None, cmes=lambda body: None, **kwargs):
    done = wind_checks.with_checks(result or found(), CONDITIONS, ORBITS.__getitem__, fetch=wind or Wind(), cmes_of=cmes, **kwargs)
    return done, done.events[0].attributes


def hours(a):
    return a[f"{KEY}_hours_passed"], a[f"{KEY}_hours_failed"]


def test_alike_winds_pass_every_hour():
    result, a = checked()
    assert hours(a) == (48, 0) and a[f"{KEY}_same_polarity_fraction"] == 1 and result.warnings == ()
    assert a[f"{KEY}_mass_flux_ratio"] == pytest.approx(1000 * 300 * 0.01 / (8 * 400)) and a[f"{KEY}_speed_gain_km_s"] == pytest.approx(100)


@pytest.mark.parametrize("wind", [Wind(SOLO__BR=-1.0), Wind(SOLO__protonDensity=1.0), Wind(PSP__ProtonSpeed=700.0, PSP__protonDensity=400.0)],
                         ids=["polarity", "mass flux", "acceleration"])
def test_one_check_that_fails_is_enough(wind):
    assert hours(checked(wind)[1]) == (0, 48)


def test_the_partner_is_compared_when_it_sees_the_source():
    """10 degrees apart and 0.9 au further: its wind passes more than 4 days later."""
    seen = 0.9 * 1.495978707e8 / 400 + 10 / 360 * 25.38 * DAY
    changes = lambda times: np.where(times < START + seen + DAY, 1.0, -1.0)
    passed, failed = hours(checked(Wind(SOLO__BR=changes))[1])
    assert passed + failed == 48 and passed == pytest.approx(24, abs=1)


def test_an_opposite_polarity_fails_even_without_plasma_data():
    _, a = checked(Wind(SOLO__ProtonSpeed=None, SOLO__BR=lambda times: np.where(times < START + 5.5 * DAY, 1.0, -1.0)))
    passed, failed = hours(a)
    assert passed == 0 and 0 < failed < 48 and f"{KEY}_mass_flux_ratio" not in a


def test_hours_in_a_cme_do_not_pass():
    """Until 15 hours after its end."""
    asked = []

    def cmes(body):
        asked.append(body)
        return [Cme(START - DAY, START + 9 * HOUR)] if body == "Parker Solar Probe" else None
    result, a = checked(result=found(partners=("Solar Orbiter", "Stereo-A")), cmes=cmes)
    assert hours(a) == (24, 24) and a[f"{KEY}_cme_fraction"] == 0.5
    assert len(result.events) == 2 and sorted(asked) == sorted(set(asked))  # each list is read once
    assert f"{KEY}_cme_fraction" not in checked()[1]


@pytest.mark.parametrize("distance, speed, density", [(0.1, True, True), (0.2, True, False), (0.4, False, False)])
def test_parker_is_completed_by_span_i_where_it_sees_the_whole_wind(distance, speed, density):
    wind = Wind(PSP__ProtonSpeed=None, PSP__protonDensity=None, PSP__VEL_RTN_SUN=300.0, PSP__DENS=1000.0)
    orbits = ORBITS | {"Parker Solar Probe": at(distance, 0)}
    done = wind_checks.with_checks(found(), CONDITIONS, orbits.__getitem__, fetch=wind, cmes_of=lambda body: None)
    a = done.events[0].attributes
    assert (f"{KEY}_speed_gain_km_s" in a, f"{KEY}_mass_flux_ratio" in a) == (speed, density)


def test_the_acceleration_is_not_tested_at_the_same_distance():
    """30 km/s between 0.9 and 1 au would be a gain of 650 km/s for ten times the distance."""
    orbits = ORBITS | {"Parker Solar Probe": at(0.9, 0)}
    wind = Wind(PSP__ProtonSpeed=370.0, PSP__protonDensity=10.0)
    done = wind_checks.with_checks(found(), CONDITIONS, orbits.__getitem__, fetch=wind, cmes_of=lambda body: None)
    a = done.events[0].attributes
    assert a[f"{KEY}_hours_passed"] > 0 and f"{KEY}_speed_gain_km_s" not in a


def test_what_cannot_be_had_is_said_and_drops_nothing():
    result, a = checked(Wind(SOLO__BR=ConnectionError("x"), PSP__BR=ConnectionError("x")))
    assert len(result.events) == 1 and hours(a) == (0, 0)
    warning, = result.warnings
    assert "CDAWeb does not answer" in warning and "Parker Solar Probe" in warning and "Solar Orbiter" in warning


def test_a_body_without_products_is_left_as_it_is():
    orbits = ORBITS | {"JUICE": at(1.0, 10)}
    search = found().search.model_copy(update={"partners": ("JUICE",)})
    result = with_places(engine.find(search, CONDITIONS, orbits.__getitem__), orbits.__getitem__)
    done = wind_checks.with_checks(result, CONDITIONS, orbits.__getitem__, fetch=Wind(), cmes_of=lambda body: None)
    assert hours(done.events[0].attributes) == (0, 0)


def test_other_searches_download_nothing():
    wind = Wind()
    search = found().search.model_copy(update={"conditions": (found().search.conditions[0].model_copy(
        update={"id": "sciqlop_conjunctions.radial_alignment"}),)})
    result = engine.find(search, CONDITIONS, ORBITS.__getitem__)
    assert wind_checks.with_checks(result, CONDITIONS, ORBITS.__getitem__, fetch=wind) is result and wind.asked == []


def test_it_can_be_cancelled():
    with pytest.raises(Cancelled):
        checked(cancel=lambda: True)


def test_the_table_has_one_column_for_all_and_the_details_are_told():
    result, _ = checked(Wind(SOLO__BR=lambda times: np.where(times < START + 5.5 * DAY, 1.0, -1.0)))
    result = replace(result, events=(result.events[0], replace(result.events[0], attributes=result.events[0].attributes | {
        f"{KEY}_hours_passed": 0, f"{KEY}_hours_failed": 48})))
    titles = [c.title for c in columns(result, CONDITIONS)]
    cell, none = (r[titles.index("Winds alike")] for r in rows(result, CONDITIONS))
    passed, failed = hours(result.events[0].attributes)
    assert cell.text == f"{passed} of {passed + failed} h" and none.text == "0 of 48 h" and cell.key > none.key
    told = about(result.events[0])
    assert "same polarity" in told and "mass flux ratio 0.938" in told and "speed gain of 100 km/s" in told and "CMEs not checked" in told
    assert ("Those with winds alike at times", (0,)) in picks(result.events)
    unknown, _ = checked(Wind(SOLO__BR=None))
    assert rows(unknown, CONDITIONS)[0][titles.index("Winds alike")].text == "not known"
    assert "Winds alike" not in [c.title for c in columns(found(), CONDITIONS)]


def test_each_partner_has_its_checks_when_all_are_needed(monkeypatch):
    monkeypatch.setitem(ORBITS, "Earth", at(1.0, 12))
    wind = Wind(SOLO__BR=-1.0)
    wind.values |= {("OMNI", "BR"): 1.0, ("OMNI", "V"): 400.0, ("OMNI", "N"): 8.0}
    result, a = checked(wind, found(("Solar Orbiter", "Earth"), match="all"))
    assert a[f"Solar_Orbiter_{KEY}_hours_passed"] == 0 and a[f"Earth_{KEY}_hours_passed"] == 48
    titles = [c.title for c in columns(result, CONDITIONS)]
    assert rows(result, CONDITIONS)[0][titles.index("Winds alike")].text == "0 of 48 h / 48 of 48 h"


def test_looking_up_the_wind_also_compares_it(monkeypatch):
    from sciqlop_conjunctions import measurements
    from sciqlop_conjunctions.api import ConjunctionsApi

    from .test_api import Conditions
    monkeypatch.setattr(measurements, "_from_cdaweb", Wind())
    a = ConjunctionsApi(Conditions(*BUILTIN)).with_measured_wind(found(), orbits=ORBITS).events[0].attributes
    assert hours(a) == (48, 0) and a["reference_measured_wind_speed"] == 300
