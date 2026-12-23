from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from pydantic import ValidationError

from sciqlop_conjunctions.model import Limit, Search

OK = dict(name="n", reference="JUICE", partners=["Earth"], start="2024-01-01", stop="2024-02-01",
          conditions=[{"id": "sciqlop_conjunctions.radial_alignment"}])


def test_json_round_trip():
    s = Search(**OK)
    assert Search.model_validate_json(s.model_dump_json()) == s


def test_times_without_zone_are_utc_and_others_are_converted():
    assert Search(**OK).start == datetime(2024, 1, 1, tzinfo=timezone.utc)
    s = Search(**{**OK, "start": "2024-01-01T02:00:00+02:00"})
    assert s.start == datetime(2024, 1, 1, tzinfo=timezone.utc) and s.start.utcoffset() == timedelta(0)


@pytest.mark.parametrize("change", [
    {"stop": "2023-01-01"}, {"partners": []}, {"partners": ["Earth", "Earth"]}, {"partners": ["JUICE"]},
    {"conditions": []}, {"conditions": OK["conditions"] * 2}, {"merge_gap": -1}, {"min_duration": -1},
    {"name": ""}, {"name": "a//b"}, {"name": "JUICE/Earth"}, {"match": "some"}, {"stpe": 60},
    {"merge_gap": float("nan")}, {"min_duration": float("inf")}])
def test_bad_searches_are_refused(change):
    with pytest.raises(ValidationError):
        Search(**{**OK, **change})


@pytest.mark.parametrize("bad", [{}, {"min": 2, "max": 1}, {"max": float("nan")}, {"min": float("-inf")}])
def test_limit_needs_a_bound_in_order(bad):
    with pytest.raises(ValidationError):
        Limit(**bad)


def test_margin():
    v = np.array([np.nan, 1.0, 4.0, 9.0])
    np.testing.assert_allclose(Limit(max=5).margin(v), [np.nan, 4, 1, -4])
    np.testing.assert_allclose(Limit(min=2, max=5).margin(v), [np.nan, -1, 1, -4])


def test_best_is_the_smallest_within_the_limit_unless_there_is_only_a_lower_bound():
    v = np.array([np.nan, 1.0, 4.0, 9.0])
    assert (Limit(max=5).best(v), Limit(min=2).best(v), Limit(min=2, max=5).best(v), Limit(min=5, max=6).best(v)) == (1, 3, 2, 2)


@pytest.mark.parametrize("year", ["2024", 2024, "2024.5", 1704067200.0])
def test_a_bare_number_is_not_a_date(year):
    with pytest.raises(ValidationError, match="2024-01-01"):  # pydantic would read it as seconds since 1970
        Search(**{**OK, "start": year})


def test_datetimes_are_dates():
    assert Search(**{**OK, "start": datetime(2024, 1, 1)}) == Search(**OK)
