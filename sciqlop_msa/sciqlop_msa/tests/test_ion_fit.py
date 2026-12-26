"""Plasma and background told apart from the number of ions, on simulated spectra whose truth is known."""
import numpy as np
import pytest

from sciqlop_msa import ion_fit, moments_fit
from sciqlop_msa.moments_source import DaySpectra

A = moments_fit.SPECIES_MASS_TABLE["h_plus"][0]
ENERGY = np.logspace(0, np.log10(39200), 64)


def maxwellian_ions(n, T, energy=ENERGY):
    f = moments_fit.maxwellian(energy, n, T, A)
    return f / moments_fit.flux_to_phase_space_density(energy, 1.0, A, 1) / moments_fit.FLUX_PER_ION


def sent_flux(ions):
    """The flux in the files: MSA only sends the rounded square root of the number of ions."""
    return np.rint(np.sqrt(ions)) ** 2 * moments_fit.FLUX_PER_ION


def day_of(ions):
    return DaySpectra(time=np.array([1736300000.0]), energy=ENERGY, flux=sent_flux(ions)[np.newaxis, :])


def _fits(expected, count=20, model="auto"):
    rng = np.random.default_rng(1)
    return [ion_fit.background_candidates(ENERGY, sent_flux(rng.poisson(expected)), A, model)[0] for _ in range(count)]


def test_a_faint_plasma_over_a_background_keeps_its_density_and_temperature():
    fits = _fits(maxwellian_ions(0.25, 1500.0) + 0.5)

    assert np.median([fit.n_tot for fit in fits]) == pytest.approx(0.25, rel=0.1)
    assert np.median([fit.T_c for fit in fits]) == pytest.approx(1500.0, rel=0.1)
    assert np.median([fit.params["background"] for fit in fits]) == pytest.approx(0.5, rel=0.3)


@pytest.mark.parametrize("background", [0.01, 0.5, 1.5])
def test_a_background_is_not_taken_for_cold_ions(background):
    fits = _fits(maxwellian_ions(0.25, 1500.0) + background)

    assert sum(fit.T_c < 500 for fit in fits) <= 1


def test_real_cold_ions_are_found_over_the_background():
    fits = _fits(maxwellian_ions(0.25, 1500.0) + maxwellian_ions(0.2, 30.0) + 0.5)

    assert all(fit.model == "2max" for fit in fits)
    assert np.median([fit.T_c for fit in fits]) == pytest.approx(30.0, rel=0.2)
    assert np.median([fit.T_hot for fit in fits]) == pytest.approx(1500.0, rel=0.1)


def test_a_background_alone_is_not_a_plasma():
    fits = _fits(np.full(64, 0.3), count=40)

    assert sum(fit.above_background for fit in fits) <= 3


def test_a_bright_plasma_far_from_a_maxwellian_is_still_followed():
    """The errors of its points are tiny. Alone, they reject every model."""
    shape = np.exp(0.2 * np.sin(np.arange(64)))
    fits = _fits((maxwellian_ions(5.0, 150.0) + maxwellian_ions(2.0, 2500.0)) * 100 * shape, count=5)

    assert all(moments_fit.accepted_fit([fit], moments_fit.CHI2_MAX_BACKGROUND) for fit in fits)
    assert np.median([fit.n_tot for fit in fits]) == pytest.approx(700.0, rel=0.15)


def test_the_errors_are_the_spread_of_the_fits():
    fits = _fits(maxwellian_ions(1.0, 100.0) + maxwellian_ions(1.0, 2000.0) + 0.3, count=40)

    for moment in ("n_tot", "T_c", "T_hot"):
        spread = np.std([np.log(getattr(fit, moment)) for fit in fits])
        assert spread / 1.8 < np.median([fit.errors[moment] for fit in fits]) < spread * 1.8, moment


@pytest.mark.parametrize("model", [m for m in moments_fit.MODEL_CHOICES.values() if m != "auto"])
def test_every_model_can_be_asked_for(model):
    fits = _fits(maxwellian_ions(1.0, 100.0) + maxwellian_ions(1.0, 2000.0) + 0.3, count=1, model=model)

    assert fits[0].model == model


def test_missing_values_are_left_out():
    ions = np.random.default_rng(2).poisson(maxwellian_ions(1.0, 800.0) + 0.2)
    flux = sent_flux(ions)
    flux[10:14] = np.nan

    fit = ion_fit.background_candidates(ENERGY, flux, A, "auto")[0]

    assert fit.T_c == pytest.approx(800.0, rel=0.15)


def test_the_same_fit_gives_the_moments_of_a_3d_distribution_seen_through_two_windows():
    """What MSA will send from orbit: 64 energies in 36 directions, most of them empty. Here only a third
    of the sky is seen, and the plasma flows."""
    n, T, velocity, background = 3.0, 400.0, np.array([250e3, -100e3, 50e3]), 0.02
    rng = np.random.default_rng(0)
    theta, phi = np.meshgrid(np.radians([30, 60, 90, 120]), np.radians(np.arange(0, 120, 40)), indexing="ij")
    look = np.stack([np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)], -1).reshape(-1, 3)
    m = moments_fit.ion_mass_kg(A)
    speed = np.sqrt(2 * ENERGY * moments_fit.ELEMENTARY_CHARGE / m)
    v = speed[:, None, None] * look
    ions_per_f = 1 / moments_fit.flux_to_phase_space_density(ENERGY, 1.0, A, 1) / moments_fit.FLUX_PER_ION / 12

    def expected(p):
        relative = 0.5 * m * np.sum((v - 1e5 * p[3:]) ** 2, -1) / moments_fit.ELEMENTARY_CHARGE
        return np.exp(p[0]) + ions_per_f[:, None] * moments_fit.maxwellian(relative, np.exp(p[1]), np.exp(p[2]), A)

    truth = np.array([np.log(background), np.log(n), np.log(T), *velocity / 1e5])
    roots = ion_fit.ion_roots(sent_flux(rng.poisson(expected(truth))))
    fit = ion_fit.fit_ions(roots, expected, start=[-3.0, 0.0, 5.0, 0.0, 0.0, 0.0],
                           bounds=([-7, -7, 0, -10, -10, -10], [7, 9, 10, 10, 10, 10]))

    assert np.mean(roots == 0) > 0.5
    assert np.exp(fit.x[1]) == pytest.approx(n, rel=0.15)
    assert np.exp(fit.x[2]) == pytest.approx(T, rel=0.15)
    np.testing.assert_allclose(fit.x[3:] * 1e5, velocity, atol=30e3)


def test_the_exact_derivatives_are_those_of_the_misfit():
    ions = np.random.default_rng(4).poisson(maxwellian_ions(1.0, 100.0) + maxwellian_ions(20.0, 2000.0) + 0.3)
    spectrum = ion_fit._Spectrum(ENERGY, sent_flux(ions), A)
    p = np.log([0.4, 0.8, 120.0, 15.0, 1700.0])

    def misfit(p):
        return ion_fit.misfit(spectrum.roots, spectrum.maxwellians(p)[0])

    numeric = np.stack([(misfit(p + step) - misfit(p - step)) / 2e-4 for step in 1e-4 * np.eye(5)], axis=1)
    expected, growth = spectrum.maxwellians(p)
    exact = ion_fit.misfit_slope(spectrum.roots, expected)[:, None] * growth

    np.testing.assert_allclose(exact, numeric, atol=2e-2 * np.abs(numeric).max())


def test_the_starting_points_are_far_from_each_other():
    """Neighbours lead to the same solution, and the best one is then missed."""
    ions = np.random.default_rng(4).poisson(maxwellian_ions(1.0, 100.0) + maxwellian_ions(20.0, 2000.0) + 0.3)
    temperatures = [t for *_, t in ion_fit._Spectrum(ENERGY, sent_flux(ions), A).starts(2)]

    assert len(temperatures) == 3
    for i, one in enumerate(temperatures):
        for other in temperatures[:i]:
            assert np.abs(np.log(one / other)).max() > np.log(3.5)
