"""The errors of the moments, against what refitting noisy copies of the same spectrum gives."""
import numpy as np
import pytest

from sciqlop_msa import moments_fit as mf
from sciqlop_msa.moments_errors import measurement_sigma, moment_errors

ENERGY = np.logspace(0, np.log10(39200), 64)
A = mf.SPECIES_MASS_TABLE["h_plus"][0]
TWO_POPULATIONS = dict(model="2max", nc=10.0, Tc=100.0, nh=20.0, Th=1000.0)
FLUX_PER_F = 1.0 / mf.flux_to_phase_space_density(ENERGY, np.ones(64), A, 1)


def _spectrum(params):
    return sum(mf.model_components(params, ENERGY, A).values()) * FLUX_PER_F


def _measured(flux, rng):
    """What MSA sends: a random number of ions, rounded by the square-root compression."""
    ions = rng.poisson(flux / mf.FLUX_PER_ION)
    return np.round(np.sqrt(ions)) ** 2 * mf.FLUX_PER_ION


def _fit(flux, model):
    f_obs = flux / FLUX_PER_F
    used = mf.usable_points(flux, f_obs)
    fit = mf.FIT_MODELS[model](ENERGY, f_obs, used, A)
    return fit, moment_errors(fit, ENERGY[used], f_obs[used], flux[used], A)


def test_the_errors_are_the_spread_of_noisy_copies():
    rng = np.random.default_rng(0)
    fits = [_fit(_measured(_spectrum(TWO_POPULATIONS), rng), "2max") for _ in range(40)]

    for moment in ("n_tot", "T_c", "T_hot"):
        spread = np.std([np.log(getattr(fit, moment)) for fit, _ in fits])
        predicted = np.median([errors[moment] for _, errors in fits])
        assert spread / 1.6 < predicted < spread * 1.6, moment


def test_a_halo_at_the_limit_of_kappa_does_not_fix_the_hot_temperature():
    halo = dict(model="max_kap", nc=5.0, Tc=100.0, nh=0.5, Th=3000.0, kappa=1.56)

    _, errors = _fit(_measured(_spectrum(halo), np.random.default_rng(0)), "max_kap")

    assert errors["T_hot"] > np.log(3) and errors["n_tot"] < 0.5


def test_a_moment_the_points_say_nothing_about_has_an_infinite_error():
    flux = _spectrum(TWO_POPULATIONS)
    invisible_core = mf.FitResult(20.0, 1.0, 1000.0, "2max", 0.0, {**TWO_POPULATIONS, "nc": 1e-300, "Tc": 1.0})
    used = flux > 1e5

    errors = moment_errors(invisible_core, ENERGY[used], (flux / FLUX_PER_F)[used], flux[used], A)

    assert errors["T_c"] == np.inf


def test_the_error_of_a_point_comes_from_its_ions_and_the_rounding():
    one, hundred = measurement_sigma(np.array([1.0, 100.0]) * mf.FLUX_PER_ION)

    assert one == pytest.approx(10 * hundred)
    assert hundred == pytest.approx(np.sqrt(1 / 100 + 1 / 300))  # 100 ions, and n = 10 ± 1/√12


def test_a_population_that_is_not_there_has_no_error():
    fit, errors = _fit(_spectrum(dict(model="max", nc=10.0, Tc=300.0)), "max")

    assert np.isnan(fit.T_hot) and errors["T_hot"] == np.inf and errors["T_c"] < 0.1
