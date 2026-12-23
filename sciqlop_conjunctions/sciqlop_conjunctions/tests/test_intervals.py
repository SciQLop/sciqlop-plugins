import numpy as np

from sciqlop_conjunctions.intervals import Span, drop_short, intersect, merge, spans_within

T = np.arange(6.0)


def test_edges_are_interpolated():
    assert spans_within(T, np.array([-1, 1, 1, -3, -1, -1.])) == [Span(0.5, 2.25)]


def test_window_edges_are_cut():
    assert spans_within(T, np.ones(6)) == [Span(0, 5, True, True)]


def test_missing_data_cuts_and_is_never_bridged():
    m = np.array([-1, 1, 1, np.nan, 1, -1.])
    assert spans_within(T, m) == [Span(0.5, 2, False, True), Span(4, 4.5, True, False)]


def test_a_lone_sample_between_gaps_is_not_an_interval():
    assert spans_within(T, np.array([np.nan, 1, np.nan, -1, -1, -1])) == []


def test_all_missing_or_empty():
    assert spans_within(T, np.full(6, np.nan)) == []
    assert spans_within(np.array([]), np.array([])) == []


def test_intersect_keeps_the_flags_of_the_edges_used():
    assert intersect([Span(0, 5, True, False)], [Span(3, 9, False, True)]) == [Span(3, 5)]
    assert intersect([Span(0, 2), Span(4, 6)], [Span(1, 5)]) == [Span(1, 2), Span(4, 5)]
    assert intersect([Span(0, 1)], [Span(1, 2)]) == []


def test_merge_then_drop():
    s = [Span(0, 1), Span(2, 3), Span(9, 10, False, True)]
    assert merge(s, 1) == [Span(0, 3), Span(9, 10, False, True)]
    assert merge(s, 0) == s
    assert drop_short(merge(s, 1), 2) == [Span(0, 3)]
