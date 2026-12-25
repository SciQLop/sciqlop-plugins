from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from sciqlop_conjunctions import engine
from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.measurements import fetch_field, fetch_speed, with_measured_wind
from sciqlop_conjunctions.model import Search
from sciqlop_conjunctions.orbits import AU_KM, CircularOrbit

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
DAY = 86400.0
ORBITS = {"Earth": CircularOrbit(1, 0, T0), "Solar Orbiter": CircularOrbit(0.5, 1, T0),
          "Parker Solar Probe": CircularOrbit(0.72, 5.4, T0), "JUICE": CircularOrbit(0.6, 2, T0)}


def downloaded(times, values):
    """What Speasy gives, without fill values."""
    data = SimpleNamespace(time=times, values=values)
    data.replace_fillval_by_nan = lambda inplace, convert_to_float: data
    return data


def find(condition="radial_alignment", partners=("Solar Orbiter",), stop="2024-12-01", **kwargs):
    search = Search(name="s", reference="Earth", partners=partners, start="2024-01-01", stop=stop,
                    conditions=[{"id": f"sciqlop_conjunctions.{condition}"}], **kwargs)
    return engine.find(search, {c.id: c for c in BUILTIN}, ORBITS.__getitem__)


def hourly(speed):
    """An archive where a body's speed is `speed(times)`."""
    asked = []

    def fetch(body, start, stop):
        asked.append((body, start, stop))
        times = np.arange(start - start % 3600, stop + 3600, 3600.0)
        return times, speed(times)
    fetch.asked = asked
    return fetch


def test_the_median_speed_and_how_much_was_measured():
    result = find()
    event, = result.events
    middle = (event.start.timestamp() + event.stop.timestamp()) / 2
    fetch = hourly(lambda t: np.where(t < middle, 350.0, np.nan))
    a = with_measured_wind(result, fetch).events[0].attributes
    assert a["reference_measured_wind_speed"] == a["partner_measured_wind_speed"] == 350
    assert a["reference_measured_fraction"] == pytest.approx(0.5, abs=0.01)
    assert "reference_measured_wind_speed" not in event.attributes


def test_the_partner_is_looked_at_when_it_sees_the_plasma():
    result = find("same_plasma")
    a = with_measured_wind(result, hourly(lambda t: (t - T0) / DAY)).events[0].attributes
    delay = 0.5 * AU_KM / 400 / DAY
    assert a["reference_measured_wind_speed"] - a["partner_measured_wind_speed"] == pytest.approx(delay, abs=0.05)


def test_no_measurement_is_said_without_inventing_a_speed():
    a = with_measured_wind(find(), hourly(lambda t: np.full(len(t), np.nan))).events[0].attributes
    assert a["reference_measured_fraction"] == 0 and "reference_measured_wind_speed" not in a
    a = with_measured_wind(find(), lambda *_: None).events[0].attributes
    assert a["partner_measured_fraction"] == 0


def test_a_spacecraft_without_a_product_is_named_and_not_asked():
    fetch = hourly(lambda t: 0 * t + 400)
    result = with_measured_wind(find(partners=("JUICE", "Solar Orbiter")), fetch)
    assert {body for body, *_ in fetch.asked} == {"Earth", "Solar Orbiter"} and len(fetch.asked) == 2
    assert any("JUICE" in w and "wind" in w for w in result.warnings)
    juice = next(e for e in result.events if e.partners == ("JUICE",)).attributes
    assert "reference_measured_wind_speed" in juice and "partner_measured_fraction" not in juice


def test_a_failed_download_is_a_warning_and_the_rest_is_kept():
    good = hourly(lambda t: 0 * t + 400)

    def fetch(body, start, stop):
        if body == "Earth":
            raise OSError("server is down")
        return good(body, start, stop)
    result = with_measured_wind(find(), fetch)
    assert any("Earth" in w and "server is down" in w for w in result.warnings)
    assert result.events[0].attributes["partner_measured_wind_speed"] == 400


def test_all_partners_at_once_have_their_own_speed():
    result = find("latitude_difference", ("Solar Orbiter", "Parker Solar Probe"), match="all")
    a = with_measured_wind(result, hourly(lambda t: 0 * t + 400)).events[0].attributes
    assert a["Solar_Orbiter_partner_measured_wind_speed"] == a["Parker_Solar_Probe_partner_measured_wind_speed"] == 400


def test_a_short_event_uses_the_nearest_hour():
    result = find()
    event = result.events[0]
    from dataclasses import replace
    short = replace(result, events=(replace(event, stop=event.start + timedelta(minutes=5)),))
    a = with_measured_wind(short, hourly(lambda t: 0 * t + 410)).events[0].attributes
    assert a["reference_measured_wind_speed"] == 410


def test_nothing_found_asks_nothing():
    fetch = hourly(lambda t: t)
    result = find(stop="2024-02-01")
    assert with_measured_wind(result, fetch) == result and fetch.asked == []


def test_speasy_answers_are_cleaned(monkeypatch):
    import speasy
    times = np.array(["2024-01-01T00", "2024-01-01T01", "2024-01-01T02"], dtype="datetime64[ns]")
    values = np.array([[400.0], [-1e31], [np.nan]])
    monkeypatch.setattr(speasy, "get_data", lambda *a, **k: downloaded(times, values))
    got_times, speeds = fetch_speed("Earth", T0, T0 + 7200)
    assert got_times.tolist() == [T0, T0 + 3600, T0 + 7200]
    np.testing.assert_array_equal(speeds, [400, np.nan, np.nan])
    monkeypatch.setattr(speasy, "get_data", lambda *a, **k: None)
    assert fetch_speed("Earth", T0, T0 + 7200) is None


def test_an_archive_that_ends_during_the_event_did_not_measure_it_all():
    result = find()
    event, = result.events
    middle = (event.start.timestamp() + event.stop.timestamp()) / 2

    def fetch(body, start, stop):
        times = np.arange(start, middle, 3600.0)
        return times, np.full(len(times), 400.0)
    a = with_measured_wind(result, fetch).events[0].attributes
    assert a["reference_measured_fraction"] == pytest.approx(0.5, abs=0.01)


BY_ID = {c.id: c for c in BUILTIN}
WIDE = {"wind_speed": 300, "wind_speed_max": 800}


def confirmed(condition, speeds, **kwargs):
    """The first event, looked at with the speed measured at each body."""
    search = Search(name="s", reference="Earth", partners=("Solar Orbiter",), start="2024-01-01", stop="2024-12-01",
                    conditions=[{"id": f"sciqlop_conjunctions.{condition}", "params": WIDE}])
    result = engine.find(search, BY_ID, ORBITS.__getitem__)
    fetch = lambda body, start, stop: hourly(lambda t: np.full(len(t), speeds[body]))(body, start, stop)
    return with_measured_wind(result, fetch, BY_ID, ORBITS.__getitem__).events[0].attributes


@pytest.mark.parametrize("condition", ["parker_connection", "same_plasma"])
def test_the_measured_speed_gives_the_angle_of_a_search_at_that_speed(condition):
    a = confirmed(condition, {"Earth": 450.0, "Solar Orbiter": 450.0})
    alone = Search(name="s", reference="Earth", partners=("Solar Orbiter",), start="2024-01-01", stop="2024-12-01",
                   conditions=[{"id": f"sciqlop_conjunctions.{condition}", "params": {"wind_speed": 450}}])
    event, = engine.find(alone, BY_ID, ORBITS.__getitem__).events
    assert a[f"{condition}_with_measured_wind"] == pytest.approx(event.attributes[f"{condition}_closest"], abs=0.01)
    assert a[f"{condition}_measured_wind_agrees"] is True


def test_each_spacecraft_has_its_own_spiral():
    same = confirmed("parker_connection", {"Earth": 400.0, "Solar Orbiter": 400.0})
    other = confirmed("parker_connection", {"Earth": 300.0, "Solar Orbiter": 800.0})
    assert same["parker_connection_measured_wind_agrees"] is True
    assert other["parker_connection_with_measured_wind"] > same["parker_connection_with_measured_wind"]


def test_one_measured_spacecraft_is_enough_and_none_confirms_nothing():
    nan = float("nan")
    one = confirmed("parker_connection", {"Earth": 400.0, "Solar Orbiter": nan})
    both = confirmed("parker_connection", {"Earth": 400.0, "Solar Orbiter": 400.0})
    assert one["parker_connection_with_measured_wind"] == both["parker_connection_with_measured_wind"]
    none = confirmed("parker_connection", {"Earth": nan, "Solar Orbiter": nan})
    assert "parker_connection_with_measured_wind" not in none and "parker_connection_measured_wind_agrees" not in none


def test_conditions_without_wind_are_not_confirmed():
    result = find()
    a = with_measured_wind(result, hourly(lambda t: 0 * t + 400), BY_ID, ORBITS.__getitem__).events[0].attributes
    assert not any("agrees" in name for name in a)


def test_an_event_that_cannot_be_confirmed_is_kept_with_a_warning():
    result = find("same_plasma")

    def orbits(body):
        raise OSError("no more orbits")
    after = with_measured_wind(result, hourly(lambda t: 0 * t + 400), BY_ID, orbits)
    assert len(after.events) == len(result.events) and after.events[0].attributes["reference_measured_wind_speed"] == 400
    assert any("no more orbits" in w for w in after.warnings) and len(after.warnings) == len(set(after.warnings))


def test_the_value_given_for_the_measured_wind_is_within_the_limit_when_it_agrees():
    from dataclasses import replace
    from sciqlop_conjunctions.model import Limit
    ramp = replace(BY_ID["sciqlop_conjunctions.parker_connection"],
                   with_wind=lambda r, p, times, a, b: np.linspace(1.0, 6.0, len(times)))
    result = find()
    search = result.search.model_copy(update={"conditions": (result.search.conditions[0].model_copy(
        update={"id": ramp.id, "limit": Limit(min=2, max=5)}),)})
    a = with_measured_wind(replace(result, search=search), hourly(lambda t: 0 * t + 400), {ramp.id: ramp},
                           ORBITS.__getitem__).events[0].attributes
    assert a["parker_connection_measured_wind_agrees"] is True and a["parker_connection_with_measured_wind"] == pytest.approx(2, abs=0.01)


def test_cancelling_stops_before_the_next_download():
    from sciqlop_conjunctions.model import Cancelled
    fetch = hourly(lambda t: 0 * t + 400)
    with pytest.raises(Cancelled):
        with_measured_wind(find(), fetch, cancel=lambda: len(fetch.asked) >= 1)
    assert len(fetch.asked) == 1


def test_it_says_where_the_wind_was_measured():
    nan = float("nan")
    assert confirmed("parker_connection", {"Earth": 400.0, "Solar Orbiter": 420.0})["wind_measured_at"] == "Earth, Solar Orbiter"
    assert confirmed("parker_connection", {"Earth": 400.0, "Solar Orbiter": nan})["wind_measured_at"] == "Earth"
    assert confirmed("parker_connection", {"Earth": nan, "Solar Orbiter": nan})["wind_measured_at"] == ""


def test_the_events_that_cannot_be_confirmed_are_counted():
    result = find("same_plasma", ("Solar Orbiter", "Parker Solar Probe"), stop="2027-01-01")

    def orbits(body):
        raise OSError("no more orbits")
    after = with_measured_wind(result, hourly(lambda t: 0 * t + 400), BY_ID, orbits)
    assert len(result.events) > 1 and any(f"{len(result.events)} events" in w for w in after.warnings)


def nothing(times):
    return np.full(len(times), np.nan)


def at_parker(fetch, backup, **kwargs):
    return with_measured_wind(find(partners=("Parker Solar Probe",), stop="2027-01-01"), fetch, fetch_backup=backup, **kwargs)


def test_parkers_own_instrument_is_used_for_events_without_hourly_data():
    backup = hourly(lambda t: 0 * t + 305)
    result = at_parker(hourly(nothing), backup)
    a = result.events[0].attributes
    assert a["partner_measured_wind_speed"] == 305 and a["partner_measured_fraction"] == pytest.approx(1, abs=0.05)
    assert a["partner_measured_wind_instrument"] == "SPAN-i" and "reference_measured_wind_instrument" not in a
    assert {body for body, *_ in backup.asked} == {"Parker Solar Probe"} and len(result.events) > 1
    for event in result.events:
        asked = [(start, stop) for _, start, stop in backup.asked if start < event.stop.timestamp() and stop > event.start.timestamp()]
        assert asked[0][0] <= event.start.timestamp() - 3600 and asked[-1][1] == pytest.approx(event.stop.timestamp() + 3600)
        assert all(stop == start for (_, stop), (start, _) in zip(asked, asked[1:]))
        assert sum(stop - start for start, stop in asked) < (event.stop - event.start).total_seconds() + 3 * 3600


def test_the_hourly_data_comes_first():
    backup = hourly(lambda t: 0 * t + 305)
    a = at_parker(hourly(lambda t: 0 * t + 400), backup).events[0].attributes
    assert a["partner_measured_wind_speed"] == 400 and "partner_measured_wind_instrument" not in a and backup.asked == []


def test_nothing_from_the_instrument_either_is_not_measured():
    a = at_parker(hourly(nothing), lambda *_: None).events[0].attributes
    assert a["partner_measured_fraction"] == 0 and "partner_measured_wind_instrument" not in a


def test_a_failure_of_the_instrument_data_is_said_once_and_the_events_are_kept():
    def backup(*_):
        raise OSError("server is down")
    result = at_parker(hourly(nothing), backup)
    assert len(result.events) > 1 and result.events[0].attributes["partner_measured_fraction"] == 0
    assert len([w for w in result.warnings if "SPAN-i" in w and "server is down" in w]) == 1


def test_cancelling_stops_before_the_next_instrument_download():
    from sciqlop_conjunctions.model import Cancelled
    backup = hourly(lambda t: 0 * t + 305)
    with pytest.raises(Cancelled):
        at_parker(hourly(nothing), backup, cancel=lambda: len(backup.asked) >= 1)
    assert len(backup.asked) == 1


def test_instrument_data_becomes_hourly_speeds(monkeypatch):
    import speasy
    from sciqlop_conjunctions.measurements import fetch_backup
    times = np.array(["2024-01-01T00:10", "2024-01-01T00:20", "2024-01-01T00:30", "2024-01-01T02:10"], dtype="datetime64[ns]")
    values = np.array([[300.0, 40, 0], [-1e31] * 3, [-300.0, 40, 0], [400.0, 0, 0]])
    asked = []
    monkeypatch.setattr(speasy, "get_data", lambda product, *a, **k: asked.append(product) or downloaded(times, values))
    got_times, speeds = fetch_backup("Parker Solar Probe", T0, T0 + 3 * 3600)
    assert asked == ["cda/PSP_SWP_SPI_SF00_L3_MOM/VEL_RTN_SUN"]
    assert got_times.tolist() == [T0 + 1800, T0 + 2.5 * 3600]
    np.testing.assert_allclose(speeds, [np.hypot(300, 40), 400])
    monkeypatch.setattr(speasy, "get_data", lambda *a, **k: None)
    assert fetch_backup("Parker Solar Probe", T0, T0 + 7200) is None


def failing(*_):
    raise OSError("server is down")


def test_parkers_own_instrument_is_also_used_when_the_hourly_data_cannot_be_had():
    def fetch(body, start, stop):
        return failing() if body == "Parker Solar Probe" else hourly(nothing)(body, start, stop)
    result = at_parker(fetch, hourly(lambda t: 0 * t + 305))
    assert result.events[0].attributes["partner_measured_wind_speed"] == 305
    assert any("server is down" in w for w in result.warnings)


def test_an_answer_without_a_single_point_is_nothing(monkeypatch):
    import speasy
    from sciqlop_conjunctions.measurements import fetch_backup, fetch_speed
    empty = SimpleNamespace(time=np.array([], "datetime64[ns]"), values=np.empty((0, 1)))
    monkeypatch.setattr(speasy, "get_data", lambda *a, **k: empty)
    assert fetch_speed("Parker Solar Probe", T0, T0 + 7200) is None and fetch_backup("Parker Solar Probe", T0, T0 + 7200) is None


def test_the_same_event_with_several_partners_is_downloaded_once():
    backup = hourly(lambda t: 0 * t + 305)
    search = Search(name="s", reference="Parker Solar Probe", partners=("Earth", "Solar Orbiter"), start="2024-01-01", stop="2024-03-01",
                    conditions=[{"id": "sciqlop_conjunctions.reference_sun_distance", "limit": {"max": 5}}])
    result = engine.find(search, BY_ID, ORBITS.__getitem__)
    assert len(result.events) == 2
    with_measured_wind(result, hourly(nothing), fetch_backup=backup)
    assert len(backup.asked) == len(set(backup.asked))
    assert all(stop - start <= 10 * 86400 for _, start, stop in backup.asked)


def test_hourly_medians_of_a_long_event_are_quick():
    """0.1 s, up to 2 s on a machine busy compiling; 57 s when each hour looks through all the samples."""
    import time
    from sciqlop_conjunctions.measurements import _hourly
    times = np.arange(T0, T0 + 120 * 86400, 7.0)
    before = time.thread_time()
    hours, speeds = _hourly(times, np.where(times < T0 + 3600, 300.0, 400.0))
    assert time.thread_time() - before < 10
    assert len(hours) == 120 * 24 and speeds[0] == 300 and (speeds[1:] == 400).all()


def test_undeclared_fill_values_of_a_field_are_not_measurements(monkeypatch):
    import speasy
    times = np.array(["2020-09-27", "2020-09-28"], dtype="datetime64[ns]")
    monkeypatch.setattr(speasy, "get_data", lambda *a, **k: downloaded(times, np.array([[1.0, 2.0, 2.0], [-1e30, 1.0, 1.0]])))
    _, field = fetch_field("STA_L2_MAGPLASMA_1M/BFIELDRTN", 0.0, 1.0)
    assert list(field[0]) == [1, 2, 2] and np.isnan(field[1, 0]) and field[1, 1] == 1


def no_answer():
    from speasy.core.exceptions import HostDown, UnknownProvider
    from urllib3.exceptions import ConnectTimeoutError, MaxRetryError
    return [HostDown("cdaweb.gsfc.nasa.gov did not answer a recent request"), UnknownProvider("Can't find a provider for cda/X"),
            MaxRetryError(None, "https://cdaweb.gsfc.nasa.gov/WS", ConnectTimeoutError("timed out")), TimeoutError("timed out")]


@pytest.mark.parametrize("error", no_answer(), ids=lambda e: type(e).__name__)
def test_a_server_that_does_not_answer_is_said_in_plain_words(error):
    from sciqlop_conjunctions.measurements import why
    assert why(error) == "CDAWeb does not answer"


def test_another_problem_is_told_as_it_is():
    from sciqlop_conjunctions.measurements import why
    assert why(ValueError("a bug")) == "a bug" and why(KeyError()) == "KeyError()"


def test_what_could_not_be_asked_is_not_called_unmeasured():
    result = at_parker(failing, failing)
    assert not any(name.endswith("measured_fraction") for event in result.events for name in event.attributes)


def test_one_line_tells_which_spacecraft_could_not_be_asked():
    result = with_measured_wind(find(), failing)
    line, = (w for w in result.warnings if "server is down" in w)
    assert "Earth, Solar Orbiter" in line


def test_a_silent_cdaweb_is_said_once_even_for_parker():
    def silent(*_):
        raise ConnectionError("no route")
    result = at_parker(silent, silent)
    assert len([w for w in result.warnings if "CDAWeb does not answer" in w]) == 1
