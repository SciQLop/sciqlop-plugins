"""Did the data change between two versions of a file?"""
import numpy as np
import pycdfpp
import pytest

from cdf_workbench.compare_values import compare_all, compare_variable
from cdf_workbench.document import from_cdf
from cdf_workbench.edits import set_variable_attribute, Attribute

T0 = np.datetime64("2020-01-01T00:00:00", "ns")


def doc(values, seconds=None, **others):
    cdf = pycdfpp.CDF()
    seconds = np.arange(len(values)) if seconds is None else np.asarray(seconds)
    cdf.add_variable("Epoch", T0 + seconds * np.timedelta64(1, "s"), pycdfpp.DataType.CDF_TIME_TT2000)
    cdf.add_variable("B", np.asarray(values), attributes={"DEPEND_0": "Epoch"})
    for name, other in others.items():
        cdf.add_variable(name, other)
    return from_cdf(cdf)


def compared(a, b, name="B"):
    return compare_variable(a, name, b, name)


def test_the_same_values_missing_ones_included():
    result = compared(doc([1.0, np.nan, 3.0]), doc([1.0, np.nan, 3.0]))
    assert result.same and result.summary == "identical"


def test_changed_records_and_where_the_change_is_the_largest():
    old, new = np.ones((5, 3)), np.ones((5, 3))
    new[1, 0], new[3, 2] = 1.5, -4.0
    result = compared(doc(old), doc(new))
    assert not result.same
    assert result.summary == "2 of 5 records differ"
    assert result.old == "1.0 at 2020-01-01T00:00:03.000, [2]"
    assert result.new == "-4.0 at 2020-01-01T00:00:03.000, [2]"


def test_a_value_that_became_missing_is_a_change():
    result = compared(doc([1.0, 2.0]), doc([1.0, np.nan]))
    assert result.summary == "1 of 2 records differ" and result.new.startswith("nan at ")


def test_records_are_matched_by_time():
    result = compared(doc([1.0, 2.0, 3.0], [0, 1, 2]), doc([2.0, 3.5, 4.0, 5.0], [1, 2, 3, 4]))
    assert result.summary == "1 of 2 common records differ, 1 only in the first file, 2 only in the second"
    assert result.old.startswith("3.0 at 2020-01-01T00:00:02")


def test_without_a_time_another_number_of_records_is_said():
    a, b = doc([1.0], X=np.arange(3)), doc([1.0], X=np.arange(4))
    result = compared(a, b, "X")
    assert not result.same and result.summary == "not the same number of records: 3 and 4"


def test_a_time_variable_with_more_records():
    result = compared(doc([1.0, 2.0], [0, 1]), doc([1.0, 2.0, 3.0], [0, 1, 2]), "Epoch")
    assert not result.same
    assert result.summary == "the 2 common records are identical, 1 only in the second"


def test_times_that_repeat_are_matched_by_position_or_not_at_all():
    same_length = compared(doc([1.0, 2.0, 3.0], [0, 0, 1]), doc([1.0, 2.0, 9.0], [0, 0, 1]))
    assert same_length.summary == "1 of 3 records differ"
    other_length = compared(doc([1.0, 2.0, 3.0], [0, 0, 1]), doc([1.0, 2.0], [0, 1]))
    assert other_length.summary == "not the same number of records: 3 and 2"


def test_shifted_times_are_a_change_of_the_time_variable_only():
    a, b = doc([1.0, 2.0], [0, 1]), doc([1.0, 2.0], [5, 6])
    assert compared(a, b, "Epoch").summary == "2 of 2 records differ"
    assert compared(a, b).same


def test_other_dimensions_can_not_be_compared():
    result = compared(doc(np.ones((4, 3))), doc(np.ones((4, 2))))
    assert not result.same and result.summary == "not comparable: records of 3 and 2 values"


def test_large_integers_are_compared_exactly():
    a = doc([1.0], X=np.array([5, 2**62 + 1]))
    b = doc([1.0], X=np.array([3, 2**62 + 2]))
    result = compared(a, b, "X")
    assert result.summary == "2 of 2 records differ" and result.old.startswith("5 at record 0")


def test_text():
    a, b = (doc([1.0], L=np.array([b"Bx", last], dtype="S2")) for last in (b"By", b"Bz"))
    result = compared(a, b, "L")
    assert result.summary == "1 of 2 records differ" and result.old.startswith("By") and result.new.startswith("Bz")


def test_text_against_numbers():
    a, b = doc([1.0], L=np.array([b"Bx"], dtype="S2")), doc([1.0], L=np.array([1.0]))
    assert compared(a, b, "L").summary == "not comparable: CDF_UCHAR and CDF_DOUBLE"


def test_every_common_variable_is_compared_and_a_renamed_one_follows():
    a, b = doc([1.0, 2.0], K=np.ones(3)), doc([1.0, 2.5], Z=np.ones(3))
    results = compare_all(a, b, {"Epoch": "Epoch", "B": "B", "K": "Z"})
    assert {name: r.same for name, r in results.items()} == {"Epoch": True, "B": False, "K": True}


def test_a_variable_that_can_not_be_read_does_not_stop_the_others():
    from dataclasses import replace
    a, b = doc([1.0]), doc([1.0])

    def broken():
        raise RuntimeError("bad block")
    a = replace(a, variables={**a.variables, "B": replace(a["B"], load_values=broken)})
    results = compare_all(a, b, {"B": "B", "Epoch": "Epoch"})
    assert results["B"].summary == "not compared: bad block" and results["Epoch"].same


def test_cancelling_stops_between_variables():
    a = doc([1.0])
    assert compare_all(a, a, {"B": "B"}, cancelled=lambda: True) == {}
