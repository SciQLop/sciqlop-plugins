"""Every event of a search at a glance, a row per partner."""
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QHelpEvent
from PySide6.QtWidgets import QApplication

from sciqlop_conjunctions.model import Event
from sciqlop_conjunctions.timeline import Timeline, ticks

START = datetime(2024, 1, 1, tzinfo=timezone.utc)
STOP = datetime(2025, 1, 1, tzinfo=timezone.utc)


def event(day, days, *partners):
    return Event(start=START + timedelta(days=day), stop=START + timedelta(days=day + days), partners=partners, attributes={})


EVENTS = (event(10, 20, "A"), event(100, 0.1, "B"), event(200, 30, "A", "B"))


@pytest.fixture
def view(qtbot):
    v = Timeline()
    qtbot.addWidget(v)
    v.show_events(EVENTS, START, STOP, {"A": QColor("red"), "B": QColor("blue")})
    v.resize(600, v.height())
    v.show()
    return v


def test_each_event_is_drawn_in_the_row_of_its_partners(view):
    assert [(i, partner) for i, partner, _ in view.bars()] == [(0, "A"), (1, "B"), (2, "A"), (2, "B")]
    (_, _, a), (_, _, b), (_, _, late_a), (_, _, late_b) = view.bars()
    assert a.top() == late_a.top() < b.top() == late_b.top()
    assert a.right() < b.left() < late_a.left() < late_a.right() <= view.width()


def test_a_short_event_can_still_be_seen_and_clicked(qtbot, view):
    short = view.bars()[1][2]
    assert short.width() >= 3
    with qtbot.waitSignal(view.chosen, timeout=500) as chosen:
        qtbot.mouseClick(view, Qt.LeftButton, pos=short.center().toPoint() + QPoint(3, 0))
    assert chosen.args == [1]


def test_a_click_beside_every_event_chooses_none(qtbot, view):
    with qtbot.assertNotEmitted(view.chosen, wait=50):
        qtbot.mouseClick(view, Qt.LeftButton, pos=QPoint(view.width() - 5, int(view.bars()[1][2].center().y())))


def test_close_events_are_told_apart_by_the_nearest(qtbot, view):
    view.show_events((event(10, 0.1, "A"), event(12, 0.1, "A")), START, STOP, {})
    second = view.bars()[1][2]
    with qtbot.waitSignal(view.chosen, timeout=500) as chosen:
        qtbot.mouseClick(view, Qt.LeftButton, pos=second.center().toPoint())
    assert chosen.args == [1]


def test_only_partners_with_an_event_have_a_row(view):
    two = view.height()
    view.show_events(EVENTS[:1], START, STOP, {"A": QColor("red"), "B": QColor("blue")})
    assert view.height() < two


def test_an_event_under_the_pointer_is_named(view):
    from PySide6.QtWidgets import QToolTip
    at = view.bars()[0][2].center().toPoint()
    QApplication.sendEvent(view, QHelpEvent(QEvent.ToolTip, at, view.mapToGlobal(at)))
    assert "A, 2024-01-11 00:00 to 2024-01-31 00:00" in QToolTip.text()


@pytest.mark.parametrize("start, stop, expected", [
    ("2024-01-01", "2025-01-01", ["2024-01", "2024-03", "2024-05", "2024-07", "2024-09", "2024-11", "2025-01"]),
    ("2020-09-12", "2020-10-02", ["2020-09-15", "2020-09-20", "2020-09-25", "2020-09-30"]),
    ("2018-08-12", "2030-01-01", ["2020", "2022", "2024", "2026", "2028", "2030"]),
])
def test_ticks_are_round_dates(start, stop, expected):
    a, b = (datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in (start, stop))
    assert [text for _, text in ticks(a, b)] == expected


@pytest.mark.parametrize("days", [0.01, 0.2, 1, 3, 9, 40, 100, 200, 500, 1500, 9000, 40000])
def test_any_period_has_a_few_ticks_inside(days):
    stop = START + timedelta(days=days)
    found = ticks(START, stop)
    assert 1 <= len(found) <= 8 and all(START <= when <= stop for when, _ in found)
    assert len({text for _, text in found}) == len(found)


def _drawing_time(view, n):
    from time import thread_time
    view.show_events(tuple(event(360 * i / n, 0.02, "A", "B") for i in range(n)), START, STOP, {})
    before = thread_time()
    view.grab()
    return thread_time() - before


def test_drawing_time_only_grows_with_the_number_of_events(view):
    """A ratio, not seconds: it holds on a busy machine too. Ten times more events, 100 times longer if quadratic."""
    assert _drawing_time(view, 4000) < 30 * _drawing_time(view, 400)
