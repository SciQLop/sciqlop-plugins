"""How precisely a fit knows its density and temperatures.

The errors of the points are propagated to the moments through the finished fit, which works the
same for every model: https://en.wikipedia.org/wiki/Propagation_of_uncertainty (linear least squares
with weights that are not the inverse of the variances).
"""
import numpy as np

from .moments_fit import FLUX_PER_ION, FitResult, density, model_components, temperatures

MOMENTS = ("n_tot", "T_c", "T_hot")
# Beyond a factor of three, a moment can be changed by that much and the fit stays as good: checked on
# the kappa halos of 2025-01-08 and 2024-09-04. The error is then too large for its linear estimate.
NOT_FIXED = np.log(3.0)
_LARGEST_BAR = np.log(10.0)
_STEP = 1e-4


def measurement_sigma(flux: np.ndarray) -> np.ndarray:
    """Error of ln f at each point: the random number of ions N, and the rounding of √N on board."""
    with np.errstate(divide="ignore", invalid="ignore"):
        ions = flux / FLUX_PER_ION
        return np.sqrt(1.0 / ions + 4.0 / 12.0 / ions)


def bounds(value: np.ndarray, error: np.ndarray) -> tuple:
    """The ends of an error bar, no longer than a factor of ten each way."""
    factor = np.exp(np.minimum(error, _LARGEST_BAR))
    return value / factor, value * factor


def _moments(params: dict) -> np.ndarray:
    return np.array([density(params), *temperatures(params)])


def _log_derivatives(function, params: dict) -> np.ndarray:
    """d ln(function) / d ln(parameter), one column per parameter."""
    def moved(name, step):
        return np.log(function({**params, name: params[name] * np.exp(step)}))

    return np.stack([(moved(name, _STEP) - moved(name, -_STEP)) / (2 * _STEP)
                     for name in params if name != "model"], axis=-1)


def carried_errors(params: dict, covariance: np.ndarray) -> dict:
    """Relative error (of the logarithm) of each moment, from the covariance of the logarithms of the
    parameters; infinite when it is not known."""
    slopes = _log_derivatives(_moments, params)
    variances = np.einsum("mp,pq,mq->m", slopes, covariance, slopes)
    return {name: float(np.sqrt(v)) if np.isfinite(v) and v >= 0 else np.inf for name, v in zip(MOMENTS, variances)}


def moment_errors(fit: FitResult, energy: np.ndarray, f_obs: np.ndarray, flux: np.ndarray, A: float) -> dict:
    """Of a fit where every point weighs the same. `energy`, `f_obs` and `flux` are the points it used."""
    def log_model_input(params):
        return sum(model_components(params, energy, A).values())

    sigma = measurement_sigma(flux)
    residual = (np.log(f_obs) - np.log(log_model_input(fit.params))) / sigma
    excess = max(1.0, np.sum(residual ** 2) / (len(energy) - fit.parameter_count))
    jacobian = _log_derivatives(log_model_input, fit.params)
    try:
        inverse = np.linalg.inv(jacobian.T @ jacobian)
    except np.linalg.LinAlgError:
        return dict.fromkeys(MOMENTS, np.inf)
    follows = inverse @ (jacobian.T * sigma)  # each parameter, each point
    return carried_errors(fit.params, excess * follows @ follows.T)
