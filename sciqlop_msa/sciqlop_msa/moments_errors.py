"""How precisely a fit knows its density and temperatures.

The errors of the points are propagated to the moments through the finished fit, which works the
same for every model: https://en.wikipedia.org/wiki/Propagation_of_uncertainty (linear least squares
with weights that are not the inverse of the variances).
"""
import numpy as np

from .moments_fit import FLUX_PER_COUNT, FitResult, effective_temperature, model_components, poisson_sigma

MOMENTS = ("n_tot", "T_c", "T_eff")
# Beyond a factor of three, a moment can be changed by that much and the fit stays as good: checked on
# the kappa halos of 2025-01-08 and 2024-09-04. The error is then too large for its linear estimate.
NOT_FIXED = np.log(3.0)
_LARGEST_BAR = np.log(10.0)
# The onboard compression keeps n = round(sqrt(counts / 13)).
_COMPRESSION_COUNTS = 13.0
_STEP = 1e-4


def measurement_sigma(flux: np.ndarray) -> np.ndarray:
    """Error of ln f at each point: random counts, and the rounding of the onboard compression."""
    with np.errstate(divide="ignore", invalid="ignore"):
        counts = flux / FLUX_PER_COUNT
        rounding = 2.0 / np.sqrt(12.0) * np.sqrt(_COMPRESSION_COUNTS / counts)
    return np.hypot(poisson_sigma(flux), rounding)


def bounds(value: np.ndarray, error: np.ndarray) -> tuple:
    """The ends of an error bar, no longer than a factor of ten each way."""
    factor = np.exp(np.minimum(error, _LARGEST_BAR))
    return value / factor, value * factor


def _moments(params: dict) -> np.ndarray:
    n_tot = sum(value for name, value in params.items() if name.startswith("n"))
    return np.array([n_tot, params["Tc"], effective_temperature(params)])


def _log_derivatives(function, params: dict) -> np.ndarray:
    """d ln(function) / d ln(parameter), one column per parameter."""
    def moved(name, step):
        return np.log(function({**params, name: params[name] * np.exp(step)}))

    return np.stack([(moved(name, _STEP) - moved(name, -_STEP)) / (2 * _STEP)
                     for name in params if name != "model"], axis=-1)


def moment_errors(fit: FitResult, energy: np.ndarray, f_obs: np.ndarray, flux: np.ndarray, A: float,
                  weighted: bool) -> dict:
    """Relative error (of the logarithm) of each moment; infinite when the points do not fix it.
    `energy`, `f_obs` and `flux` are the points the fit used."""
    def log_model_input(params):
        return sum(model_components(params, energy, A).values())

    sigma = measurement_sigma(flux)
    residual = (np.log(f_obs) - np.log(log_model_input(fit.params))) / sigma
    excess = max(1.0, np.sum(residual ** 2) / (len(energy) - fit.parameter_count))
    jacobian = _log_derivatives(log_model_input, fit.params)
    weight = 1.0 / poisson_sigma(flux) ** 2 if weighted else np.ones(len(energy))
    try:
        inverse = np.linalg.inv(jacobian.T @ (weight[:, None] * jacobian))
    except np.linalg.LinAlgError:
        return dict.fromkeys(MOMENTS, np.inf)
    # How much each moment follows each point.
    influence = _log_derivatives(_moments, fit.params) @ inverse @ (jacobian.T * weight)
    errors = np.sqrt(excess * np.sum((influence * sigma) ** 2, axis=1))
    return {name: float(e) if np.isfinite(e) else np.inf for name, e in zip(MOMENTS, errors)}
