"""The accepted fits of a day as a CSV file."""
import csv
from datetime import date

import numpy as np

from .moments_compute import DayFits
from .moments_fit import FLOOR_CHOICES, MODEL_CHOICES, SPECIES_LABELS

_MOMENTS = {"n_tot": ("density_cm-3", "density_min", "density_max"),
            "T_c": ("T_core_eV", "T_core_min", "T_core_max"),
            "T_eff": ("T_effective_eV", "T_effective_min", "T_effective_max")}
_PARAMETERS = ("nc", "Tc", "nw", "Tw", "nh", "Th", "kappa")
_COLUMNS = ("time_utc", *(name for names in _MOMENTS.values() for name in names), "model", "chi2", *_PARAMETERS)


def _label_of(choices: dict, value: str) -> str:
    return next(label for label, choice in choices.items() if choice == value)


def _comments(species: str, day: date, model: str, floor: str) -> list:
    return [f"MSA fitted moments: {SPECIES_LABELS[species]}, {day}",
            f"Model: {_label_of(MODEL_CHOICES, model)}. Noise floor: {_label_of(FLOOR_CHOICES, floor)}",
            "min and max are one standard error away. 0 and inf: the data does not fix the value",
            "nc Tc: core, nw Tw: warm, nh Th: hot or halo. Densities in cm-3, temperatures in eV"]


def _with_bounds(value: float, error: float) -> tuple:
    with np.errstate(over="ignore"):
        factor = np.exp(error)
    return value, value / factor, value * factor


def _row(fits: DayFits, record: int) -> list:
    best = fits.candidates[record][0]
    moments = [f"{number:.6g}" for name in _MOMENTS
               for number in _with_bounds(getattr(fits, name)[record], fits.errors[name][record])]
    time = np.datetime64(round(fits.time[record] * 1e3), "ms")
    parameters = [f"{best.params[name]:.6g}" if name in best.params else "" for name in _PARAMETERS]
    return [f"{time}Z", *moments, best.model, f"{best.chi2:.4g}", *parameters]


def write_moments(path, fits: DayFits, species: str, day: date, model: str, floor: str) -> int:
    """How many fits were written."""
    accepted = np.flatnonzero(np.isfinite(fits.n_tot))
    with open(path, "w", newline="", encoding="utf-8") as file:
        file.writelines(f"# {line}\n" for line in _comments(species, day, model, floor))
        csv.writer(file, lineterminator="\n").writerows([_COLUMNS, *(_row(fits, record) for record in accepted)])
    return len(accepted)
