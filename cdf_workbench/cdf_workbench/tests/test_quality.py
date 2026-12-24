import numpy as np
import pytest
from cdf_workbench.quality import analyze_quality, QualityReport


def test_quality_report_perfect_data():
    """No fill values, no out-of-range, no gaps."""
    values = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    epochs = np.arange(
        np.datetime64("2020-01-01"),
        np.datetime64("2020-01-01T00:00:05"),
        np.timedelta64(1, "s"),
    )
    report = analyze_quality(
        values=values,
        epochs=epochs,
        fill_value=-1e31,
        valid_min=0.0,
        valid_max=100.0,
    )
    assert report.fill_percentage == 0.0
    assert report.out_of_range_percentage == 0.0
    assert report.epoch_gaps == 0
    assert report.valid_percentage == 100.0


def test_quality_report_with_fill_values():
    values = np.array([1.0, -1e31, 3.0, -1e31, 5.0])
    report = analyze_quality(
        values=values, fill_value=-1e31,
    )
    assert report.fill_percentage == pytest.approx(40.0)


def test_quality_report_with_out_of_range():
    values = np.array([1.0, 2.0, 150.0, 4.0, -5.0])
    report = analyze_quality(
        values=values,
        fill_value=-1e31,
        valid_min=0.0,
        valid_max=100.0,
    )
    assert report.out_of_range_percentage == pytest.approx(40.0)


def test_quality_report_epoch_gaps():
    # Regular 1-second cadence with a 10-second gap in the middle
    epochs = np.array([0, 1, 2, 3, 13, 14, 15], dtype="datetime64[s]")
    report = analyze_quality(
        values=np.ones(7),
        epochs=epochs,
    )
    assert report.epoch_gaps == 1


def test_quality_report_no_metadata():
    """When no fill/valid range provided, only basic stats."""
    values = np.array([1.0, 2.0, 3.0])
    report = analyze_quality(values=values)
    assert report.fill_percentage == 0.0
    assert report.out_of_range_percentage == 0.0


def test_quality_report_multidimensional():
    """2D array (e.g. vector field) — quality computed over all elements."""
    values = np.array([[1.0, 2.0], [-1e31, 3.0], [4.0, -1e31]])
    report = analyze_quality(values=values, fill_value=-1e31)
    assert report.fill_percentage == pytest.approx(100.0 * 2 / 6)


def test_integer_data_with_a_nan_fillval():
    import numpy as np
    from cdf_workbench.quality import analyze_quality
    report = analyze_quality(values=np.array([1, 2, 3], dtype=np.int32), fill_value=float("nan"))
    assert report.fill_percentage == 0.0


def test_float32_fill_given_as_a_python_float_is_counted():
    import numpy as np
    from cdf_workbench.quality import analyze_quality
    report = analyze_quality(values=np.array([1.0, -1e31], dtype=np.float32), fill_value=-1e31)
    assert report.fill_percentage == 50.0


def test_nan_fillval_on_float_data_matches_nan_values():
    import numpy as np
    from cdf_workbench.quality import fill_mask
    assert fill_mask(np.array([1.0, np.nan]), float("nan")).tolist() == [False, True]


def test_valid_limits_given_per_component_are_applied_to_each():
    """LANL MPA Time_PB5: year, day of the year, milliseconds."""
    times = np.array([[2005, 216, 0], [2005, 216, 86000], [2005, 400, 172000]])

    report = analyze_quality(times, valid_min=(1992, 1, 0), valid_max=(2020, 366, 86399000))

    assert report.out_of_range_percentage == pytest.approx(100 / 9)


def test_valid_limits_that_match_no_dimension_are_read_loosely():
    report = analyze_quality(np.array([-3.0, 5.0, 50.0]), valid_min=(0.0, -5.0), valid_max=(10.0, 20.0))

    assert report.out_of_range_percentage == pytest.approx(100 / 3)


def test_nan_is_missing_whatever_the_fillval():
    report = analyze_quality(np.array([1.0, np.nan, -1e31, 4.0]), fill_value=-1e31, valid_min=0.0)

    assert report.fill_percentage == 50.0 and report.out_of_range_percentage == 0.0


T0 = np.datetime64("2020-01-01T00:00:00", "ns")


def _times(*seconds):
    return T0 + (np.array(seconds) * 1e9).astype("timedelta64[ns]")


def test_a_regular_time_has_no_problem():
    from cdf_workbench.quality import analyze_times
    report = analyze_times(_times(0, 2, 4, 6))
    assert (report.total, report.step, report.problems) == (4, 2.0, {})


def test_gaps_repeated_and_backward_times_are_found_where_they_are():
    from cdf_workbench.quality import analyze_times
    report = analyze_times(_times(0, 1, 2, 2, 3, 20, 21, 19, 22))
    assert {k: list(v) for k, v in report.problems.items()} == {"gap": [5], "repeated": [3], "backwards": [7]}


@pytest.mark.parametrize("filler", ["0000-01-01", "1707-09-22", "9999-12-31", "NaT"])
def test_a_missing_time_is_not_a_jump(filler):
    from cdf_workbench.quality import analyze_times
    times = _times(0, 1, 2, 3, 4).astype("datetime64[ms]")
    times[2] = np.datetime64(filler)
    assert {k: list(v) for k, v in analyze_times(times).problems.items()} == {"missing": [2]}


def test_no_time_or_a_single_one():
    from cdf_workbench.quality import analyze_times
    assert analyze_times(_times()).problems == {} and analyze_times(_times(1)).step is None
