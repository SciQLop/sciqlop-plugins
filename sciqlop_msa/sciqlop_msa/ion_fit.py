"""Plasma and background fitted together to the number of ions MSA detected.

A faint spectrum is a list of small numbers of ions, many of them zero. A background gives the same
number of ions on every energy step (and in every direction), a plasma does not: so both are fitted, and
the empty steps count as much as the others. Nothing here needs a floor, nor knows about energies: the
expected number of ions can be an array of any shape, for one spectrum or for a 3D distribution.
"""
from dataclasses import replace
from itertools import combinations

import numpy as np
from scipy.optimize import least_squares
from scipy.special import gammaln, logsumexp

from .moments_errors import carried_errors
from .moments_fit import (FLUX_PER_ION, POPULATIONS_OF, FitResult, fit_result, flux_to_phase_space_density,
                          maxwellian, model_components)

# A plasma is not exactly made of Maxwellians: on bright spectra they miss the points by about this much.
# Without it, the thousands of ions of a peak would decide alone.
MODEL_PRECISION = 0.25
# Two Maxwellians follow the spectra as well as a kappa, and their temperatures are fixed by the data.
AUTO_MODELS_WITH_BACKGROUND = ("max", "2max")

# Closer than 3 % of an error bar to what SciPy's default finds, on 2024-09-04, a third faster.
_PRECISE_ENOUGH = 1e-5

_FEW = 8  # up to this rounded square root the exact probabilities are used, above it a normal law
_LOG_IONS = np.linspace(np.log(1e-6), np.log(1e7), 6000)


def _surprise_of(root: int) -> np.ndarray:
    """How surprising `root` is for each expected number of ions of _LOG_IONS: 0 for the most likely one,
    then in standard deviations (https://en.wikipedia.org/wiki/Deviance_(statistics))."""
    ions = np.arange(np.ceil(max(root - 0.5, 0) ** 2), np.floor((root + 0.5) ** 2) + 1)[:, None]
    log_probability = logsumexp(ions * _LOG_IONS - np.exp(_LOG_IONS) - gammaln(ions + 1), axis=0)
    best = log_probability.argmax()
    side = np.where(np.arange(len(_LOG_IONS)) < best, 1.0, -1.0)
    return side * np.sqrt(2 * (log_probability[best] - log_probability))


_SURPRISE = np.stack([_surprise_of(root) for root in range(_FEW + 1)])


def ion_roots(flux: np.ndarray) -> np.ndarray:
    """What MSA sent: the square root of the number of ions, rounded."""
    return np.rint(np.sqrt(flux / FLUX_PER_ION)).astype(int)


def _tolerance(roots: np.ndarray) -> np.ndarray:
    return np.sqrt(1 + 3 * (MODEL_PRECISION * roots / 2) ** 2)


def _table_around(roots: np.ndarray, expected: np.ndarray) -> tuple:
    """The surprise tabulated just below and just above `expected`, and where it is between them."""
    position = (np.log(np.maximum(expected, 1e-6)) - _LOG_IONS[0]) / (_LOG_IONS[1] - _LOG_IONS[0])
    position = np.clip(position, 0, len(_LOG_IONS) - 1.001)
    below, row = position.astype(int), np.minimum(roots, _FEW)
    return _SURPRISE[row, below], _SURPRISE[row, below + 1], position - below


def misfit(roots: np.ndarray, expected: np.ndarray) -> np.ndarray:
    """Distance between the ions seen and expected, in standard deviations."""
    before, after, where = _table_around(roots, expected)
    many = np.sqrt(3) * (roots - np.sqrt(expected))  # √N varies by 1/4, its rounding by 1/12
    return np.where(roots <= _FEW, before + where * (after - before), many) / _tolerance(roots)


def misfit_slope(roots: np.ndarray, expected: np.ndarray) -> np.ndarray:
    """Derivative of the misfit with the logarithm of the expected ions."""
    before, after, _ = _table_around(roots, expected)
    few, many = (after - before) / (_LOG_IONS[1] - _LOG_IONS[0]), -np.sqrt(3 * expected) / 2
    return np.where(roots <= _FEW, few, many) / _tolerance(roots)


def fit_ions(roots: np.ndarray, expected, start, bounds: tuple, jacobian="2-point"):
    """SciPy's result, for `expected` the function that gives the ions of each bin from the parameters."""
    low, high = np.asarray(bounds, dtype=float)
    return least_squares(lambda p: misfit(roots, expected(p)).ravel(), np.clip(start, low + 1e-6, high - 1e-6),
                         jac=jacobian, bounds=(low, high), x_scale="jac", max_nfev=100, ftol=_PRECISE_ENOUGH,
                         xtol=_PRECISE_ENOUGH)


# All the parameters are fitted by their logarithm.
_BOUNDS = {"background": (1e-3, 1e3), "n": (1e-3, 1e4), "T": (1.0, 2e4), "kappa": (1.55, 12.0)}
_START_TEMPERATURES = np.geomspace(1, 1.6e4, 22)
# On 636 real spectra, three starts a factor 4 apart in a temperature find what the twelve best ones find, in
# a quarter of the time: the best ones are neighbours, they lead to the same solution.
_STARTS_TRIED, _STEPS_APART = 3, 3


def _bounds_of(names: list) -> tuple:
    return tuple(np.log([_BOUNDS[name if name in _BOUNDS else name[0]] for name in names]).T)


def _far_apart(starts: list) -> list:
    """The first starts that differ enough from those before them."""
    kept = []
    for *amounts, steps in starts:
        if len(kept) < _STARTS_TRIED and all(np.abs(steps - other).max() >= _STEPS_APART for *_, other in kept):
            kept.append((*amounts, steps))
    return [(*amounts, _START_TEMPERATURES[steps]) for *amounts, steps in kept]


class _Spectrum:
    """The energy steps of one record that hold a value."""

    def __init__(self, energy: np.ndarray, flux: np.ndarray, A: float):
        seen = np.isfinite(flux)
        self.energy, self.A, self.roots = energy[seen], A, ion_roots(flux[seen])
        self._ions_per_f = 1.0 / flux_to_phase_space_density(self.energy, 1.0, A, 1) / FLUX_PER_ION

    def ions(self, f: np.ndarray) -> np.ndarray:
        return f * self._ions_per_f

    def penalised(self, result) -> float:
        """Lower is better, a parameter has to earn its place:
        https://en.wikipedia.org/wiki/Bayesian_information_criterion"""
        return 2 * result.cost + len(result.x) * np.log(len(self.roots))

    def background_alone(self) -> float:
        start = [np.log(max(np.mean(self.roots ** 2), 0.01))]
        return self.penalised(fit_ions(self.roots, lambda p: np.full(len(self.roots), np.exp(p[0])), start,
                                       _bounds_of(["background"])))

    def starts(self, count: int) -> list:
        """(background, densities, temperatures) that follow the points well: with the temperatures chosen
        in a list the rest is a linear least-squares, solved for every choice at once."""
        ions = self.roots.astype(float) ** 2
        weight = 1 / np.sqrt(ions + 0.5 + (MODEL_PRECISION * ions) ** 2)
        columns = np.stack([np.ones(len(ions)), *(self.ions(maxwellian(self.energy, 1.0, T, self.A))
                                                  for T in _START_TEMPERATURES)], axis=1) * weight[:, None]
        scale = columns.max(axis=0)
        columns, target = columns / scale, ions * weight
        products, projected = columns.T @ columns, columns.T @ target
        found = []
        for with_background in (True, False):
            chosen = np.array([(0,) * with_background + pick
                               for pick in combinations(range(1, len(scale)), count)])
            normal = products[chosen[:, :, None], chosen[:, None, :]] + 1e-9 * np.eye(chosen.shape[1])
            weights = np.linalg.solve(normal, projected[chosen][..., None])[..., 0]
            gain = np.sum(weights * projected[chosen], axis=1)
            for i in np.flatnonzero((weights > 0).all(axis=1)):
                amounts = weights[i] / scale[chosen[i]]
                background, densities = (amounts[0], amounts[1:]) if with_background else (0.0, amounts)
                found.append((gain[i], background, densities, chosen[i][-count:] - 1))
        return _far_apart([start[1:] for start in sorted(found, key=lambda start: -start[0])])

    def maxwellians(self, p: np.ndarray) -> tuple:
        """The ions expected from the logarithms of a background, then of densities and temperatures; and
        the derivative of their logarithm with each of these."""
        background, *populations = np.exp(p)
        parts, slopes = [np.full(len(self.energy), background)], [np.ones(len(self.energy))]
        for n, T in zip(populations[::2], populations[1::2]):
            ions = self.ions(maxwellian(self.energy, n, T, self.A))
            parts += [ions, ions]
            slopes += [np.ones(len(ions)), self.energy / T - 1.5]
        expected = background + sum(parts[1::2])
        return expected, np.stack([part * slope for part, slope in zip(parts, slopes)], axis=1) / expected[:, None]

    def _exact_jacobian(self, p: np.ndarray) -> np.ndarray:
        expected, growth = self.maxwellians(p)
        return misfit_slope(self.roots, expected)[:, None] * growth

    def fit(self, model: str):
        """(penalised misfit, FitResult), or None when no combination of positive densities is close."""
        shapes = POPULATIONS_OF[model]
        names = ["background", *(name for _, n, T in shapes for name in (n, T))]
        names += ["kappa"] if any(shape == "kappa" for shape, *_ in shapes) else []

        def params(p):
            return {"model": model, **dict(zip(names, np.exp(p)))}

        def expected(p):
            return self.ions(sum(model_components(params(p), self.energy, self.A).values()))

        jacobian = "2-point" if "kappa" in names else self._exact_jacobian
        results = []
        for background, densities, temperatures in self.starts(len(shapes)):
            start = [background, *np.stack([densities, temperatures], axis=1).ravel(), 4.0][:len(names)]
            results.append(fit_ions(self.roots, expected, np.log(np.maximum(start, 1e-6)), _bounds_of(names),
                                    jacobian))
        if not results:
            return None
        best = min(results, key=lambda result: result.cost)
        return self.penalised(best), self._as_fit(best, params(best.x))

    def _as_fit(self, result, params: dict) -> FitResult:
        chi2 = 2 * result.cost / max(len(self.roots) - len(result.x), 1)
        try:
            covariance = np.linalg.inv(result.jac.T @ result.jac) * max(chi2, 1.0)
        except np.linalg.LinAlgError:
            covariance = np.full((len(result.x),) * 2, np.inf)
        return replace(fit_result(params, chi2), errors=carried_errors(params, covariance))


def background_candidates(energy: np.ndarray, flux: np.ndarray, A: float, model: str = "auto") -> list:
    """Every model fitted with a background, the best first. `energy` is the kinetic energy in eV."""
    spectrum = _Spectrum(energy, flux, A)
    if not spectrum.roots.any():
        return []
    alone = spectrum.background_alone()
    fits = [spectrum.fit(name) for name in (AUTO_MODELS_WITH_BACKGROUND if model == "auto" else (model,))]
    ranked = sorted((fit for fit in fits if fit), key=lambda fit: fit[0])
    return [replace(fit, above_background=penalised < alone) for penalised, fit in ranked]
