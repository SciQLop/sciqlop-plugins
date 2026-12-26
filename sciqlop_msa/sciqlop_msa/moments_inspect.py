"""What one record's moment fit saw and produced, as arrays ready to plot.

Pure functions over the cached DayFits: nothing here refits, so the fit inspector
can follow a slider at interactive speed.
"""
import logging
from dataclasses import dataclass
from datetime import date

import numpy as np

from .credentials import login_problem
from .moments_compute import MIN_POINTS_TO_FIT, DayFits, fit_day
from .moments_errors import NOT_FIXED
from .moments_fit import (BACKGROUND, DEFAULT_FLOOR, FIT_MODELS, FLUX_PER_ION, MODEL_CHOICES, SPECIES_LABELS,
                          SPECIES_MASS_TABLE, FitResult, accepted_fit, chi2_limit, floor_flux,
                          flux_to_phase_space_density, kinetic_energy_eV, model_components, populations, usable_points)
from .moments_source import DaySpectra, fetch_day

log = logging.getLogger(__name__)

BEST_CURVE_LABELS = ("core", "warm", "hot", "background", "total")
CANDIDATE_MODELS = tuple(FIT_MODELS)
MODEL_LABELS = {model: label for label, model in MODEL_CHOICES.items()}


@dataclass
class LoadedDay:
    spectra: "DaySpectra | None"
    fits: "DayFits | None"
    error: "str | None"


def load_day(species: str, day: date, model: str = "auto", floor: str = DEFAULT_FLOOR) -> LoadedDay:
    try:
        spectra = fetch_day(species, day)
        fits = fit_day(species, day, model, floor) if spectra is not None else None
    except Exception as e:
        log.exception("Failed to load MSA %s fits for %s", species, day)
        return LoadedDay(None, None, f"{SPECIES_LABELS[species]} on {day} could not be loaded: {e}")
    if fits is None:
        return LoadedDay(None, None, _no_data(species, day))
    return LoadedDay(spectra, fits, None)


def _no_data(species: str, day: date) -> str:
    problem = login_problem()
    advice = f" {problem} Use “Data server login” in the MSA menu." if problem else ""
    return f"No MSA data for {SPECIES_LABELS[species]} on {day}.{advice}"


def nearest_record(records: list, times: np.ndarray, time: float) -> "int | None":
    """Position in `records` of the one closest to `time`."""
    return int(np.argmin(np.abs(times[records] - time))) if records else None


@dataclass
class DayRanges:
    """What the plots must span to show every record of a day."""

    energy: tuple
    flux: tuple
    f: tuple


_ROOM = 4  # the error bar of a single ion is a factor 3.2


def _positive_range(values: np.ndarray) -> tuple:
    seen = values[np.isfinite(values) & (values > 0)]
    return (float(seen.min()) / _ROOM, float(seen.max()) * _ROOM) if len(seen) else (0.1, 10.0)


# A tenth of an ion on each energy step.
_FAINTEST_BACKGROUND_SHOWN = 0.1 * FLUX_PER_ION


def day_ranges(spectra: DaySpectra, species: str, floor: str) -> DayRanges:
    A, q = SPECIES_MASS_TABLE[species]
    energy = kinetic_energy_eV(spectra.energy, q)
    lowest_level = _FAINTEST_BACKGROUND_SHOWN if floor == BACKGROUND else floor_flux(floor)
    flux = np.append(spectra.flux.ravel(), lowest_level)
    return DayRanges(energy=(float(energy.min()), float(energy.max())), flux=_positive_range(flux),
                     f=_positive_range(flux_to_phase_space_density(spectra.energy, spectra.flux, A, q)))


def _two_digits(number: float) -> str:
    return f"{float(f'{number:.2g}'):g}"


def moment_text(value: float, error: float) -> str:
    if np.isnan(value):
        return "–"
    if error > NOT_FIXED:
        return f"{value:.3g}, not fixed by the data"
    if error > 0.5:
        return f"{value:.3g}, within a factor {np.exp(error):.2g}"
    return f"{value:.3g} ± {_two_digits(value * error)}"


def populations_text(fit: FitResult) -> str:
    parts = [f"{name} n {n:.3g}, T {T:.3g}" + (f", κ {fit.params['kappa']:.3g}" if shape == "kappa" else "")
             for name, shape, n, T in populations(fit.params)]
    background = fit.params.get("background")
    return " · ".join(parts + ([f"background {background:.2g} ions per energy step"] if background else []))


def inspectable_records(fits: DayFits, fitted_only: bool) -> list:
    return [i for i, candidates in enumerate(fits.candidates) if candidates or not fitted_only]


@dataclass
class RecordView:
    time: float
    energy: np.ndarray
    flux: np.ndarray
    f_obs: np.ndarray
    used: np.ndarray
    candidates: list
    level_flux: float  # the noise floor, or the background when it is fitted
    chi2_max: float

    @property
    def accepted(self):
        return accepted_fit(self.candidates, self.chi2_max)

    @property
    def verdict(self) -> str:
        if self.accepted:
            return f"{MODEL_LABELS[self.accepted.model]}, χ² {self.accepted.chi2:.3g}"
        if self.used.sum() < MIN_POINTS_TO_FIT:
            return f"no fit, it needs {MIN_POINTS_TO_FIT} points above the noise floor"
        if not self.candidates:
            return "no fit, no model converged"
        if not self.candidates[0].above_background:
            return "nothing above the background"
        return f"fit rejected, χ² {self.candidates[0].chi2:.3g} is above {self.chi2_max:g}"


def record_view(spectra: DaySpectra, fits: DayFits, index: int, species: str,
                floor: str = DEFAULT_FLOOR) -> RecordView:
    A, q = SPECIES_MASS_TABLE[species]
    flux, candidates = spectra.flux[index], list(fits.candidates[index])
    f_obs = flux_to_phase_space_density(spectra.energy, flux, A, q)
    return RecordView(time=float(spectra.time[index]), energy=kinetic_energy_eV(spectra.energy, q),
                      flux=flux, f_obs=f_obs, candidates=candidates, chi2_max=chi2_limit(floor),
                      **_points_and_level(flux, f_obs, candidates, floor))


def _points_and_level(flux: np.ndarray, f_obs: np.ndarray, candidates: list, floor: str) -> dict:
    if floor != BACKGROUND:
        return dict(used=usable_points(flux, f_obs, floor_flux(floor)), level_flux=floor_flux(floor))
    level = candidates[0].params["background"] * FLUX_PER_ION if candidates else np.nan
    return dict(used=np.isfinite(flux), level_flux=level)


def _nan_columns(view: RecordView, count: int) -> np.ndarray:
    return np.full((len(view.energy), count), np.nan)


def best_curves(view: RecordView, A: float) -> np.ndarray:
    """Columns follow BEST_CURVE_LABELS; those the best model lacks stay NaN."""
    curves = _nan_columns(view, len(BEST_CURVE_LABELS))
    if not view.candidates:
        return curves
    components = model_components(view.candidates[0].params, view.energy, A)
    for name, values in components.items():
        curves[:, BEST_CURVE_LABELS.index(name)] = values
    curves[:, -1] = sum(components.values())
    return curves


def candidate_totals(view: RecordView, A: float) -> np.ndarray:
    """Columns follow CANDIDATE_MODELS; a model that did not converge stays NaN."""
    totals = _nan_columns(view, len(CANDIDATE_MODELS))
    for candidate in view.candidates:
        totals[:, CANDIDATE_MODELS.index(candidate.model)] = sum(
            model_components(candidate.params, view.energy, A).values())
    return totals
