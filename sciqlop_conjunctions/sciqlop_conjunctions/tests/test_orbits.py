from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from sciqlop_conjunctions.model import Cancelled, ConjunctionError, InvalidSearch, OrbitError
from sciqlop_conjunctions.orbits import (CHUNK, SAMPLING, STEP, CircularOrbit, ThreeDViewOrbits, bodies_3dview, fetch_3dview,
                                         interpolate)

DAY = 86400.0
EARTH = CircularOrbit(1.0, 0.0)
ALWAYS = {"Earth": (0.0, 1000 * CHUNK)}


class FakeServer:
    """Serves the circular Earth orbit, minus an optional hole, and remembers what it was asked."""

    def __init__(self, step=SAMPLING, hole=(0.0, 0.0)):
        self.calls, self.step, self.hole = [], step, hole

    def __call__(self, body, start, stop, frame):
        self.calls.append((body, start, stop, frame))
        times = np.arange(start, stop, self.step)
        times = times[(times < self.hole[0]) | (times >= self.hole[1])]
        return times, EARTH(times, frame)


def orbit_of(server, coverage=ALWAYS, **kwargs):
    return ThreeDViewOrbits(server, coverage, **kwargs)("Earth")


def test_positions_match_the_source():
    times = np.arange(10 * DAY, 12 * DAY, 777.0)
    np.testing.assert_allclose(orbit_of(FakeServer())(times, "HCI"), EARTH(times, "HCI"), atol=10)  # km


def test_chunks_are_fetched_once_per_frame():
    server, times = FakeServer(), np.array([DAY, 2 * DAY])
    orbit = orbit_of(server)
    orbit(times, "HCI"), orbit(times, "HCI")
    assert [c[3] for c in server.calls] == ["HCI"]
    orbit(times, "HEEQ")
    assert [c[3] for c in server.calls] == ["HCI", "HEEQ"]


def test_every_call_covers_one_aligned_chunk():
    server = FakeServer()
    orbit_of(server)(np.array([0.5, 2.5]) * CHUNK, "HCI")
    assert [(start, stop) for _, start, stop, _ in server.calls] == [
        (0, CHUNK), (CHUNK, 2 * CHUNK), (2 * CHUNK, 3 * CHUNK)]


def test_nothing_is_fetched_outside_coverage():
    server = FakeServer()
    orbit = orbit_of(server, {"Earth": (1.5 * CHUNK, 1.75 * CHUNK)})
    positions = orbit(np.array([0.5, 1.6, 2.5]) * CHUNK, "HCI")
    assert np.isnan(positions).all(axis=1).tolist() == [True, False, True]
    assert [(start, stop) for _, start, stop, _ in server.calls] == [(1.5 * CHUNK, 1.75 * CHUNK)]


def test_a_gap_in_the_samples_is_nan_not_a_straight_line():
    orbit = orbit_of(FakeServer(hole=(5 * DAY, 6 * DAY)))
    positions = orbit(np.array([4.9, 5.5, 6.1]) * DAY, "HCI")
    assert np.isnan(positions).all(axis=1).tolist() == [False, True, False]


def test_chunk_boundaries_leave_no_gap():
    orbit = orbit_of(FakeServer())
    assert np.isfinite(orbit(np.arange(CHUNK - 3 * SAMPLING, CHUNK + 3 * SAMPLING, 60.0), "HCI")).all()
    assert np.isfinite(orbit_of(FakeServer())(np.array([CHUNK - 1.0]), "HCI")).all()


def test_nan_times_give_nan_positions():
    positions = orbit_of(FakeServer())(np.array([DAY, np.nan]), "HCI")
    assert np.isfinite(positions[0]).all() and np.isnan(positions[1]).all()
    assert np.isnan(orbit_of(FakeServer())(np.array([np.nan]), "HCI")).all()


def test_no_data_from_the_server_is_nan():
    assert np.isnan(orbit_of(lambda *_: None)(np.array([DAY]), "HCI")).all()


def test_fetch_errors_name_the_body():
    def down(*_):
        raise RuntimeError("server is down")

    with pytest.raises(OrbitError, match="Earth.*server is down") as error:
        orbit_of(down)(np.array([DAY]), "HCI")
    assert error.value.body == "Earth"


def test_on_chunk_runs_after_each_fetch_and_can_stop_it():
    server, seen = FakeServer(), []

    def stop_at_the_second():
        seen.append(len(server.calls))
        if len(seen) == 2:
            raise Cancelled()

    with pytest.raises(Cancelled):
        orbit_of(server, on_chunk=stop_at_the_second)(np.array([0.5, 3.5]) * CHUNK, "HCI")
    assert seen == [1, 2]


def test_coarse_samples_warn_once():
    orbits = ThreeDViewOrbits(FakeServer(step=4 * 3600.0), ALWAYS)
    orbit = orbits("Earth")
    orbit(np.array([DAY]), "HCI"), orbit(np.array([40 * DAY]), "HCI")
    assert len(orbits.warnings) == 1
    assert "Earth" in orbits.warnings[0] and "4 h" in orbits.warnings[0]


def test_usual_samples_do_not_warn():
    orbits = ThreeDViewOrbits(FakeServer(), ALWAYS)
    orbits("Earth")(np.array([DAY]), "HCI")
    assert orbits.warnings == []


@pytest.mark.parametrize("typed, meant", [
    ("Juice", "JUICE"), ("SolarOrbiter", "Solar Orbiter"), ("Solar Orbitr", "Solar Orbiter")])
def test_unknown_body_suggests_the_right_name(typed, meant):
    server = FakeServer()
    with pytest.raises(InvalidSearch, match=f"{typed}.*{meant}"):
        ThreeDViewOrbits(server, {"JUICE": (0, 1), "Solar Orbiter": (0, 1)})(typed)
    assert server.calls == []


def _speasy_answers(monkeypatch, answer):
    import speasy
    asked = []

    def get_data(*args, **kwargs):
        asked.append((args, kwargs))
        return answer

    monkeypatch.setattr(speasy, "get_data", get_data)
    return asked


def test_fetch_3dview_asks_speasy_for_the_body_in_the_frame(monkeypatch):
    answer = SimpleNamespace(time=np.array([0, 600], "datetime64[s]").astype("datetime64[ns]"), unit="km",
                             values=np.ones((2, 3), dtype=np.float32))
    asked = _speasy_answers(monkeypatch, answer)
    times, positions = fetch_3dview("JUICE", 0.0, DAY, "HCI")
    assert asked == [(("cdpp3dview/JUICE", datetime(1970, 1, 1, tzinfo=timezone.utc),
                       datetime(1970, 1, 2, tzinfo=timezone.utc)), {"coordinate_frame": "HCI", "sampling": "3600", "disable_proxy": True})]
    assert times.tolist() == [0, 600] and positions.dtype == np.float64 and positions.shape == (2, 3)


def test_fetch_3dview_keeps_none_and_refuses_other_units(monkeypatch):
    _speasy_answers(monkeypatch, None)
    assert fetch_3dview("JUICE", 0.0, DAY, "HCI") is None
    _speasy_answers(monkeypatch, SimpleNamespace(time=np.array([], "datetime64[ns]"), unit="AU", values=np.ones((0, 3))))
    with pytest.raises(OrbitError, match="AU"):
        fetch_3dview("JUICE", 0.0, DAY, "HCI")


def test_bodies_3dview_leaves_out_rotation_matrices(monkeypatch):
    import speasy

    def index(uid):
        return SimpleNamespace(spz_uid=lambda: uid, start_date="1970-01-01T00:00:00Z", stop_date="1970-01-02T00:00:00.500Z")

    flat = SimpleNamespace(cdpp3dview=SimpleNamespace(
        parameters={"a": index("Solar Orbiter"), "b": index("Transforms/HCI")}))
    monkeypatch.setattr(speasy.inventories, "flat_inventories", flat)
    assert bodies_3dview() == {"Solar Orbiter": (0.0, DAY + 0.5)}


@pytest.mark.parametrize("flat", [SimpleNamespace(), SimpleNamespace(cdpp3dview=SimpleNamespace(parameters={}))])
def test_3dview_unavailable_is_said_plainly(monkeypatch, flat):
    import speasy
    monkeypatch.setattr(speasy.inventories, "flat_inventories", flat)
    with pytest.raises(ConjunctionError, match="3DView.*down"):
        bodies_3dview()


BODIES = ("Parker Solar Probe", "Solar Orbiter", "SOHO", "BepiColombo", "Stereo-A", "Stereo-B", "JUICE", "Polar", "Sun")


@pytest.mark.parametrize("typed, first_hint", [
    ("PSP", "Parker Solar Probe"), ("Parker", "Parker Solar Probe"), ("Bepi", "BepiColombo"), ("SolO", "Solar Orbiter"),
    ("STA", "Stereo-A"), ("Sohoo", "SOHO")])
def test_usual_short_names_suggest_the_full_one(typed, first_hint):
    with pytest.raises(InvalidSearch, match=f"did you mean {first_hint}"):
        ThreeDViewOrbits(FakeServer(), {b: (0, 1) for b in BODIES})(typed)


def test_a_name_like_nothing_known_gets_no_hint():
    with pytest.raises(InvalidSearch, match="'Xylophone'$"):
        ThreeDViewOrbits(FakeServer(), {b: (0, 1) for b in BODIES})("Xylophone")


def test_one_missing_sample_is_bridged_but_not_two():
    times = np.arange(10) * SAMPLING
    line = np.stack([times, times, times], axis=-1)
    for missing, bridged in (([4], True), ([4, 5], False)):
        kept = np.delete(np.arange(10), missing)
        assert np.isfinite(interpolate(times[4:5], (times[kept], line[kept]))).all() == bridged


def test_coverage_dates_without_a_time_zone_are_utc(monkeypatch):
    import speasy
    body = SimpleNamespace(spz_uid=lambda: "X", start_date="2024-01-01T00:00:00", stop_date="2024-01-02T00:00:00Z")
    flat = SimpleNamespace(cdpp3dview=SimpleNamespace(parameters={"X": body}))
    monkeypatch.setattr(speasy.inventories, "flat_inventories", flat)
    assert bodies_3dview() == {"X": (1704067200.0, 1704153600.0)}


def test_pieces_are_merged_once_for_overlapping_requests(monkeypatch):
    from sciqlop_conjunctions import orbits
    merges = []
    merge = orbits._merged
    monkeypatch.setattr(orbits, "_merged", lambda chunks: merges.append(1) or merge(chunks))
    orbit = orbit_of(FakeServer())
    wide = np.arange(5 * DAY, 95 * DAY, STEP)
    first = orbit(wide, "HCI")
    np.testing.assert_array_equal(orbit(wide[100:-100], "HCI"), first[100:-100])
    np.testing.assert_array_equal(orbit(wide, "HCI"), first)
    assert len(merges) == 1
    assert np.isfinite(orbit(np.array([95 * DAY + CHUNK]), "HCI")).all()
    np.testing.assert_array_equal(orbit(wide, "HCI"), first)


def test_the_proxy_is_asked_when_3dview_does_not_answer(monkeypatch):
    import speasy
    answer = SimpleNamespace(time=np.array([0, 600], "datetime64[s]").astype("datetime64[ns]"), unit="km", values=np.ones((2, 3)))

    def get_data(*args, disable_proxy=False, **kwargs):
        if disable_proxy:
            raise OSError("3DView is down")
        return answer
    monkeypatch.setattr(speasy, "get_data", get_data)
    assert len(fetch_3dview("JUICE", 0.0, DAY, "HCI")[0]) == 2


def test_pieces_with_different_samplings_have_no_false_gaps():
    """The proxy gives a point every 10 minutes, 3DView every hour."""
    def mixed(body, start, stop, frame):
        times = np.arange(start, stop, STEP if start < 3 * CHUNK else SAMPLING)
        return times, EARTH(times, frame)
    orbits = ThreeDViewOrbits(mixed, ALWAYS)
    assert np.isfinite(orbits("Earth")(np.arange(0.5 * CHUNK, 4.5 * CHUNK, 3 * 3600.0) + 1000, "HCI")).all()
    assert orbits.warnings == []


def test_hourly_positions_are_enough_close_to_the_sun():
    """At 0.05 au, where a spacecraft turns fastest."""
    near = CircularOrbit(0.05, 0.0)
    exact, times = near, np.arange(0, 5 * DAY, 600.0)
    hourly = np.arange(0, 5 * DAY + 3600, SAMPLING)
    p, q = interpolate(times, (hourly, near(hourly, "HCI"))), exact(times, "HCI")
    cosine = (p * q).sum(axis=1) / np.linalg.norm(p, axis=1) / np.linalg.norm(q, axis=1)
    assert np.degrees(np.arccos(np.clip(cosine, -1, 1))).max() < 0.01


def _around_the_earth(times, frame):
    """25 Earth radii at most and once a day, seen from the Sun."""
    angle = 2 * np.pi * times / DAY
    return EARTH(times, frame) + 6e4 * np.stack([np.cos(angle), np.sin(angle), 0 * angle], axis=-1)


@pytest.mark.parametrize("orbit, samplings", [
    (_around_the_earth, ["3600", "600"]), (EARTH, ["3600"]), (CircularOrbit(0.05, 0.0), ["3600"]), (CircularOrbit(165.0, 0.0), ["3600"])])
def test_only_a_spacecraft_near_a_planet_needs_a_point_every_10_minutes(monkeypatch, orbit, samplings):
    import speasy
    asked = []

    def get_data(product, start, stop, sampling, **_):
        asked.append(sampling)
        times = np.arange(start.timestamp(), stop.timestamp(), float(sampling))
        return SimpleNamespace(time=(times * 1e9).astype("datetime64[ns]"), unit="km", values=orbit(times, "HCI").astype(np.float32))
    monkeypatch.setattr(speasy, "get_data", get_data)
    times, _ = fetch_3dview("X", 0.0, 5 * DAY, "HCI")
    assert asked == samplings and np.diff(times).max() == float(samplings[-1])


def test_a_hole_in_an_orbit_is_not_a_planet(monkeypatch):
    import speasy
    asked = []

    def get_data(product, start, stop, sampling, **_):
        asked.append(sampling)
        times = np.delete(np.arange(0, 5 * DAY, 3600.0), slice(20, 60))
        return SimpleNamespace(time=(times * 1e9).astype("datetime64[ns]"), unit="km", values=EARTH(times, "HCI"))
    monkeypatch.setattr(speasy, "get_data", get_data)
    fetch_3dview("X", 0.0, 5 * DAY, "HCI")
    assert asked == ["3600"]


def test_only_the_days_of_a_flyby_are_asked_every_10_minutes(monkeypatch):
    import speasy
    asked = []

    def flyby(times):
        return EARTH(times, "HCI") + np.outer(1e5 * np.exp(-((times - 30 * DAY) / 10800) ** 2), [0, 0, 1])

    def get_data(product, start, stop, sampling, **_):
        asked.append((start.timestamp(), stop.timestamp(), sampling))
        times = np.arange(start.timestamp(), stop.timestamp(), float(sampling))
        return SimpleNamespace(time=(times * 1e9).astype("datetime64[ns]"), unit="km", values=flyby(times))
    monkeypatch.setattr(speasy, "get_data", get_data)
    samples = fetch_3dview("X", 0.0, CHUNK, "HCI")
    (_, _, hourly), (start, stop, fine) = asked
    assert (hourly, fine) == ("3600", "600") and 29 * DAY < start < 30 * DAY < stop < 31 * DAY
    times = np.arange(0, CHUNK - DAY, STEP / 2)
    assert np.linalg.norm(interpolate(times, samples) - flyby(times), axis=1).max() < 250


class _Refused(Exception):
    pass


def _refuses(monkeypatch, message):
    import speasy
    asked = []

    def get_data(*args, disable_proxy=False, **kwargs):
        asked.append(disable_proxy)
        raise _Refused(f"Failed to get data with request: https://3dview/get?body=Europa Clipper&frame=HCI, got {message}")
    monkeypatch.setattr(speasy, "get_data", get_data)
    return asked


def test_no_data_for_a_part_of_an_orbit_is_a_hole_and_not_a_failure(monkeypatch):
    """3DView announces Europa Clipper until 2034, and answers so after 2030."""
    asked = _refuses(monkeypatch, "400 HTTP response: No data found: Command execution error found: 1:")
    assert fetch_3dview("Europa Clipper", 0.0, DAY, "HCI") is None
    assert asked == [True]  # the proxy would only ask 3DView again


def test_an_error_is_told_without_its_address(monkeypatch):
    _refuses(monkeypatch, "500 HTTP response: out of memory")
    with pytest.raises(OrbitError) as e:
        ThreeDViewOrbits(fetch_3dview, {"Europa Clipper": (0.0, 10 * DAY)})("Europa Clipper")(np.array([DAY]), "HCI")
    assert "https" not in str(e.value) and "500" in str(e.value) and "out of memory" in str(e.value)
