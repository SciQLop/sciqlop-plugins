"""Showing a time in SciQLop's plot panels, with the plot API replaced."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("SciQLop")
from sciqlop_conjunctions import plot_panels

T = datetime(2024, 3, 1, tzinfo=timezone.utc)


@pytest.fixture
def panels(qapp, monkeypatch):
    from SciQLop.user_api import plot
    known = {"A": SimpleNamespace(zoom_limit_seconds=86400.0, time_range=None),
             "free": SimpleNamespace(zoom_limit_seconds=0.0, time_range=None)}
    monkeypatch.setattr(plot, "plot_panel", known.get)
    monkeypatch.setattr(plot, "create_plot_panel", lambda: known.setdefault("new", SimpleNamespace(zoom_limit_seconds=86400.0, time_range=None)))
    return known


def shown(panel):
    return panel.time_range.start(), panel.time_range.stop()


def test_the_event_is_shown_whole_with_some_room(panels):
    plot_panels.show("A", T, T + timedelta(days=10))
    start, stop = shown(panels["A"])
    assert start < T.timestamp() < (T + timedelta(days=10)).timestamp() < stop
    assert panels["A"].zoom_limit_seconds >= stop - start


def test_no_zoom_limit_stays_so_and_a_new_panel_can_be_made(panels):
    plot_panels.show("free", T, T + timedelta(days=10))
    assert panels["free"].zoom_limit_seconds == 0
    plot_panels.show(None, T, T + timedelta(hours=1))
    assert shown(panels["new"])[0] < T.timestamp() and panels["new"].zoom_limit_seconds == 86400


def test_a_panel_closed_meanwhile_is_replaced_by_a_new_one(panels):
    plot_panels.show("gone", T, T + timedelta(hours=1))
    assert panels["new"].time_range is not None
