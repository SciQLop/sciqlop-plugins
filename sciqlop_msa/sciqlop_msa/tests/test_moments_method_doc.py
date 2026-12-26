"""The Method tab must describe the code as it is: a changed threshold fails here, not silently in the doc."""
import tomllib
from pathlib import Path

import pytest

from sciqlop_msa import ion_fit, moments_compute, moments_errors, moments_fit

PACKAGE = Path(moments_fit.__file__).parent
DOC = (PACKAGE / "moments_method.md").read_text()


def test_doc_names_every_model_choice():
    for label in moments_fit.MODEL_CHOICES:
        assert label in DOC, label


def test_doc_states_the_thresholds_the_code_uses():
    assert moments_fit.CHI2_MAX == 1.0 and "above **1**" in DOC
    assert moments_fit.CHI2_MAX_BACKGROUND == 16 and "above **16**" in DOC
    assert moments_compute.MIN_POINTS_TO_FIT == 6 and "fewer than **6**" in DOC
    assert set(moments_fit.AUTO_MODELS) == {"max_kap", "2max"}
    assert set(ion_fit.AUTO_MODELS_WITH_BACKGROUND) == {"max", "2max"} and "tries one and two Maxwellians" in DOC


def test_doc_ships_in_the_wheel():
    pyproject = tomllib.loads((PACKAGE.parent / "pyproject.toml").read_text())
    assert "moments_method.md" in pyproject["tool"]["setuptools"]["package-data"]["sciqlop_msa"]


def test_doc_explains_the_noise_floor_options():
    for label in moments_fit.FLOOR_CHOICES:
        assert label in DOC, label
    assert moments_fit.floor_flux("30") == 3e4 and "flux of 3·10⁴" in DOC
    assert moments_fit.floor_flux("legacy") == 1e5 and "flux of 10⁵" in DOC
    assert moments_fit.FLUX_PER_ION == 1.36e4 and "**1.36·10⁴**" in DOC
    assert ion_fit.MODEL_PRECISION == 0.25 and "**25 %**" in DOC


def test_doc_explains_the_error_bars():
    import numpy as np

    assert np.exp(moments_errors.NOT_FIXED) == pytest.approx(3) and "Beyond a factor **3**" in DOC
    assert moments_errors.bounds(1.0, np.inf)[1] == pytest.approx(10) and "stops at a factor **10**" in DOC
    one_ion = np.array([moments_fit.FLUX_PER_ION])
    assert moments_errors.measurement_sigma(one_ion)[0] == pytest.approx(1.15, abs=0.01) and "1.15/√N" in DOC
