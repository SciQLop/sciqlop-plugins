"""Python on Windows cannot convert a negative time to a date before 3.15, and planets have orbits from 1900.

The list of spacecraft came out empty there, and every name was refused.
See https://github.com/python/cpython/issues/80620
"""
import importlib
import pkgutil
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import sciqlop_conjunctions
from sciqlop_conjunctions.api import ConjunctionsApi
from sciqlop_conjunctions.conditions import BUILTIN
from sciqlop_conjunctions.model import from_epoch
from sciqlop_conjunctions.orbits import CircularOrbit

from .test_api import Conditions

BEFORE_1970 = datetime(1964, 1, 1, tzinfo=timezone.utc)


class _WindowsDatetime(datetime):
    @classmethod
    def fromtimestamp(cls, t, tz=None):
        if t < 0:
            raise OSError(22, "Invalid argument")
        return datetime.fromtimestamp(t, tz=tz)


@pytest.fixture
def windows(monkeypatch):
    for module in pkgutil.iter_modules(sciqlop_conjunctions.__path__, "sciqlop_conjunctions."):
        if not module.ispkg:
            loaded = importlib.import_module(module.name)
            if hasattr(loaded, "datetime"):
                monkeypatch.setattr(loaded, "datetime", _WindowsDatetime)


@pytest.fixture
def api():
    return ConjunctionsApi(Conditions(*BUILTIN))


def test_bodies_known_since_1900_are_listed(windows, api, monkeypatch):
    import speasy
    earth = SimpleNamespace(spz_uid=lambda: "Earth", start_date="1900-01-01T00:00:00Z", stop_date="2050-01-01T00:00:00Z")
    monkeypatch.setattr(speasy.inventories, "flat_inventories",
                        SimpleNamespace(cdpp3dview=SimpleNamespace(parameters={"Earth": earth})))
    assert api.bodies() == {"Earth": (datetime(1900, 1, 1, tzinfo=timezone.utc), datetime(2050, 1, 1, tzinfo=timezone.utc))}


def test_a_search_before_1970(windows, api):
    from sciqlop_conjunctions.presentation import about, moments
    orbits = {"Earth": CircularOrbit(1, 0, BEFORE_1970.timestamp()), "Venus": CircularOrbit(0.72, 1, BEFORE_1970.timestamp())}
    search = api.Search(name="s", reference="Earth", partners=["Venus"], start="1964-01-01", stop="1966-01-01",
                        conditions=[api.radial_alignment(max=5), api.same_plasma()])
    events = api.find(search, orbits=orbits).events
    assert events and all(e.start.year in (1964, 1965) for e in events)
    assert about(events[0]).startswith("Best match on 196") and moments(search, events[0])


def test_the_form_accepts_a_period_before_1970(windows, qtbot):
    from sciqlop_conjunctions.form import _moment, _to_datetime
    from PySide6.QtCore import QDateTime, QTimeZone
    edit = _moment("From")
    qtbot.addWidget(edit)
    edit.setDateTime(QDateTime.fromSecsSinceEpoch(int(BEFORE_1970.timestamp()), QTimeZone.utc()))
    assert _to_datetime(edit) == BEFORE_1970


@pytest.mark.parametrize("t", [0.0, 1704067200.123456, 1.9999999, 253402300799.0])
def test_from_epoch_is_the_same_as_before(t):
    assert from_epoch(t) == datetime.fromtimestamp(t, tz=timezone.utc)
