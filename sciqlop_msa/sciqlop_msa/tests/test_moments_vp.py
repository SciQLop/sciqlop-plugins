from unittest.mock import patch

import numpy as np
import pytest

from sciqlop_msa.moments_compute import DayFits


def _day_fits(day_offset_seconds=0.0):
    return DayFits(
        time=np.array([1736300000.0, 1736300060.0]) + day_offset_seconds,
        n_tot=np.array([45.0, 46.0]),
        T_c=np.array([280.0, 281.0]),
        T_hot=np.array([300.0, 301.0]),
        model=np.array(["max_kap", "max_kap"]),
        chi2=np.array([0.001, 0.002]),
        candidates=[[], []],
        errors={"n_tot": np.array([0.1, 0.1]), "T_c": np.array([0.2, np.inf]), "T_hot": np.array([0.3, 0.3])},
    )


def _day_fits_three_points():
    return DayFits(
        time=np.array([1736300000.0, 1736300060.0, 1736300120.0]),
        n_tot=np.array([45.0, 46.0, 47.0]),
        T_c=np.array([280.0, 281.0, 282.0]),
        T_hot=np.array([300.0, 301.0, 302.0]),
        model=np.array(["max_kap", "max_kap", "max_kap"]),
        chi2=np.array([0.001, 0.002, 0.003]),
        candidates=[[], [], []],
        errors={name: np.full(3, 0.1) for name in ("n_tot", "T_c", "T_hot")},
    )


def test_register_moments_vps_creates_every_moment_with_and_without_errors():
    from sciqlop_msa import moments_vp

    with patch("SciQLop.user_api.virtual_products.create_virtual_product") as mock_create:
        moments_vp.register_moments_vps()

    assert mock_create.call_count == 24
    by_path = {call.kwargs["path"]: call.kwargs for call in mock_create.call_args_list}
    assert "msa/moments_fit/h_plus/density" in by_path
    assert "msa/moments_fit/alphas/T_c" in by_path
    assert "msa/moments_fit/heavies/T_hot" in by_path
    assert "msa/moments_fit/total/density" in by_path

    def shown(path):
        assert by_path[path]["labels"] == [by_path[path]["display_name"]]
        return by_path[path]["display_name"]

    assert shown("msa/moments_fit/h_plus/density") == "H⁺ density"
    assert shown("msa/moments_fit/alphas/T_c") == "He²⁺ core temperature"
    assert shown("msa/moments_fit/heavies/T_hot") == "Heavies hot temperature (approx.)"
    assert shown("msa/moments_fit/total/density") == "All ions density (approx.)"


def test_core_and_hot_temperature_have_their_own_axis_title():
    from sciqlop_msa.moments_vp import FIELDS

    assert len({(axis_label, unit) for _, unit, axis_label, _ in FIELDS.values()}) == len(FIELDS)


def test_density_callback_returns_values_sliced_to_requested_window():
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("h_plus", "density")

    with patch("sciqlop_msa.moments_vp.fit_day", return_value=_day_fits()):
        result = callback(1736300000.0, 1736300060.0)

    assert result is not None
    assert result.values.reshape(-1).tolist() == pytest.approx([45.0, 46.0])
    assert "ground-fit" in result.meta["CATDESC"]


def test_density_callback_narrows_to_requested_window():
    """The day-bucket has three records; the requested (start, stop) window
    covers only the first two, so the third must be clipped out."""
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("h_plus", "density")

    with patch("sciqlop_msa.moments_vp.fit_day", return_value=_day_fits_three_points()):
        result = callback(1736300000.0, 1736300060.0)

    assert result is not None
    assert result.values.reshape(-1).tolist() == pytest.approx([45.0, 46.0])


def test_density_callback_catdesc_flags_approximate_species():
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("heavies", "density")

    with patch("sciqlop_msa.moments_vp.fit_day", return_value=_day_fits()):
        result = callback(1736300000.0, 1736300060.0)

    assert result is not None
    assert "Approximate" in result.meta["CATDESC"]


def test_density_callback_returns_none_when_no_data():
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("h_plus", "density")

    with patch("sciqlop_msa.moments_vp.fit_day", return_value=None):
        result = callback(1577836800.0, 1577840400.0)

    assert result is None


def test_callback_fits_with_the_model_picked_in_its_knob():
    import inspect
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("h_plus", "density")
    model = inspect.signature(callback, eval_str=True).parameters["model"]
    assert model.default == "auto"

    with patch("sciqlop_msa.moments_vp.fit_day", return_value=_day_fits()) as fit_day:
        callback(1736300000.0, 1736300060.0, model="kap")

    assert fit_day.call_args.args[2] == "kap"


def test_callback_fits_with_the_noise_floor_picked_in_its_knob():
    import inspect
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("h_plus", "density")
    assert inspect.signature(callback, eval_str=True).parameters["floor"].default == "30"

    with patch("sciqlop_msa.moments_vp.fit_day", return_value=_day_fits()) as fit_day:
        callback(1736300000.0, 1736300060.0, floor="background")

    assert fit_day.call_args.args[3] == "background"


def test_a_moment_with_its_errors_is_the_value_then_its_bounds():
    from sciqlop_msa import moments_vp

    callback = moments_vp._make_callback("h_plus", "T_c", with_errors=True)
    with patch("sciqlop_msa.moments_vp.fit_day", return_value=_day_fits()):
        value, low, high = callback(1736299999.0, 1736300061.0).values.T

    assert value.tolist() == [280.0, 281.0]
    assert low[0] == pytest.approx(280 * np.exp(-0.2)) and high[0] == pytest.approx(280 * np.exp(0.2))
    # nothing fixes the second one: a factor of ten each way, which still fits in a plot
    assert low[1] == pytest.approx(28.1) and high[1] == pytest.approx(2810.0)


def test_the_product_with_errors_names_its_three_columns():
    from sciqlop_msa import moments_vp

    with patch("SciQLop.user_api.virtual_products.create_virtual_product") as mock_create:
        moments_vp.register_moments_vps()

    by_path = {call.kwargs["path"]: call.kwargs for call in mock_create.call_args_list}
    assert by_path["msa/moments_fit/h_plus/density_errors"]["labels"] == ["H⁺ density", "Lower bound", "Upper bound"]
