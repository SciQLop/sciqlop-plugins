"""How variables and their quality are summarised in the tree and the inspector."""
import pycdfpp
import pytest

from cdf_workbench.presentation import common_prefix, quality_badge, quality_summary, row_label
from cdf_workbench.quality import QualityReport
from cdf_workbench.tree_model import VariableInfo


def _info(shape, display_type="time_series", cdf_type=pycdfpp.DataType.CDF_DOUBLE):
    return VariableInfo(name="v", shape=shape, cdf_type=cdf_type, var_type="data", display_type=display_type)


def test_row_label_is_the_size_of_the_variable():
    assert row_label(_info((555, 3))) == "555×3"
    assert row_label(_info((100,))) == "100"
    assert row_label(_info((0, 3))) == "0×3"


def test_row_label_does_not_count_the_string_length_of_text_variables():
    assert row_label(_info((4, 3, 6), cdf_type=pycdfpp.DataType.CDF_CHAR)) == "4×3"


def test_row_label_of_a_variable_that_is_the_same_for_all_records():
    from dataclasses import replace
    assert row_label(replace(_info((1, 32)), is_nrv=True)) == "NRV 32"
    assert row_label(replace(_info((1,)), is_nrv=True)) == "NRV"


@pytest.mark.parametrize("pct, expected", [(100.0, None), (99.96, None), (97.0, ("97%", "warning")),
                                           (60.0, ("60%", "warning")), (30.0, ("30%", "error"))])
def test_quality_badge_only_when_something_is_missing(pct, expected):
    assert quality_badge(pct) == expected


def test_common_prefix_ends_at_an_underscore():
    assert common_prefix(["mms1_dis_dist_fast", "mms1_dis_energy_fast", "mms1_dis_phi_fast"]) == "mms1_dis_"
    assert common_prefix(["tha_peif_density", "tha_peeb_fluxQ"]) == "tha_"
    assert common_prefix(["Epoch", "B"]) == ""
    assert common_prefix(["only_one"]) == ""


def test_quality_summary_is_one_line_with_a_level():
    perfect = QualityReport(fill_percentage=0.0, out_of_range_percentage=0.0, epoch_gaps=0, total_points=10)
    assert quality_summary(perfect) == ("✓ 100% valid · 0% fill · 0% out of range · 0 gaps", "ok")
    gappy = QualityReport(fill_percentage=2.5, out_of_range_percentage=0.5, epoch_gaps=3, total_points=10)
    assert quality_summary(gappy) == ("97% valid · 2.5% fill · 0.5% out of range · 3 gaps", "warning")
    bad = QualityReport(fill_percentage=70.0, out_of_range_percentage=0.0, epoch_gaps=0, total_points=10)
    assert quality_summary(bad)[1] == "error"


def test_a_long_name_loses_its_common_prefix_before_anything_else():
    from cdf_workbench.presentation import fitted_name
    name, prefix = "mms2_dis_bulkv_gse_fast", "mms2_dis_"

    assert fitted_name(name, prefix, 30, len) == ("mms2_dis_", "bulkv_gse_fast")
    assert fitted_name(name, prefix, 18, len) == ("…", "bulkv_gse_fast")
    assert fitted_name("Epoch", "", 3, len) == ("", "Epoch")


def test_a_tooltip_never_runs_the_markup_of_a_file():
    from cdf_workbench.presentation import tooltip

    assert tooltip("B\nMagnetic field, a < b") == "B\nMagnetic field, a < b"
    shown = tooltip("<img src='file:///etc/x'>\nB")
    assert "<img" not in shown and "&lt;img" in shown and "<br>B" in shown


def test_a_time_variable_says_its_step_and_its_problems():
    import numpy as np
    from cdf_workbench.quality import TimeReport
    assert quality_summary(TimeReport(991, 86.017, {})) == ("✓ 991 times, usually every 86.017 s", "ok")
    gap = TimeReport(991, 0.0078125, {"gap": np.array([3])})
    assert quality_summary(gap) == ("991 times, usually every 0.0078125 s · 1 gap", "warning")
    bad = TimeReport(9, 1.0, {"repeated": np.array([1, 2]), "backwards": np.array([5])})
    assert quality_summary(bad) == ("9 times, usually every 1 s · 2 repeated · 1 backwards", "error")


def test_only_times_out_of_order_or_missing_get_a_badge():
    import numpy as np
    from cdf_workbench.presentation import badge_of
    from cdf_workbench.quality import TimeReport
    assert badge_of(TimeReport(9, 1.0, {"gap": np.array([1])})) is None
    assert badge_of(TimeReport(9, 1.0, {"backwards": np.array([1])})) == ("time", "error")
    assert badge_of(QualityReport(70.0, 0.0, 0, 10)) == ("30%", "error")
