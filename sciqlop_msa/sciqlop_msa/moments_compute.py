"""Day-bucketed, cached moment fitting: fetch + fit once per (species, day),
then let moments_vp.py slice/concatenate day-buckets to an arbitrary window.

Day-bucketed (not file-signature-based) because Speasy's get_data() already
handles archive file resolution/stitching (see moments_source.py) — there's no
file path for this module to key a cache on. Flybys are 1-2 days of data, so
one day is a natural, simple cache granularity (mirrors sciqlop_radio's
day-bucketed search cache).
"""
from dataclasses import dataclass, replace
from datetime import date, timedelta
from threading import Lock

import numpy as np

from .ion_fit import background_candidates
from .moments_errors import MOMENTS, moment_errors
from .moments_fit import (BACKGROUND, DEFAULT_FLOOR, SPECIES_MASS_TABLE, accepted_fit, chi2_limit, current_floor,
                          fit_candidates, floor_flux, flux_to_phase_space_density, kinetic_energy_eV,
                          usable_points)
from .moments_source import fetch_day

MIN_POINTS_TO_FIT = 6


@dataclass
class DayFits:
    """Post-fit physical quantities (density, temperatures, model, chi2), one
    entry per input spectrum record; not raw instrument flux. `candidates`
    holds every converged model of each record, best first, rejected ones
    included, so the fit inspector can redraw them without refitting. `errors` holds the
    relative error of each of the MOMENTS."""

    time: np.ndarray
    n_tot: np.ndarray
    T_c: np.ndarray
    T_hot: np.ndarray
    model: np.ndarray
    chi2: np.ndarray
    candidates: list
    errors: dict


def _fit_day_uncached(species: str, day: date, model: str = "auto", floor: str = DEFAULT_FLOOR) -> "DayFits | None":
    spectra = fetch_day(species, day)
    if spectra is None:
        return None

    A, q = SPECIES_MASS_TABLE[species]
    n = len(spectra.time)
    n_tot = np.full(n, np.nan)
    T_c = np.full(n, np.nan)
    T_hot = np.full(n, np.nan)
    chosen_model = np.full(n, "", dtype="<U16")
    chi2 = np.full(n, np.nan)
    errors = {name: np.full(n, np.nan) for name in MOMENTS}
    candidates = [record_candidates(spectra.energy, spectra.flux[i], A, q, model, floor) for i in range(n)]

    for i in range(n):
        result = accepted_fit(candidates[i], chi2_limit(floor))
        if result is None:
            continue
        n_tot[i] = result.n_tot
        T_c[i] = result.T_c
        T_hot[i] = result.T_hot
        chosen_model[i] = result.model
        chi2[i] = result.chi2
        for name in MOMENTS:
            errors[name][i] = result.errors[name]

    return DayFits(time=spectra.time, n_tot=n_tot, T_c=T_c, T_hot=T_hot, model=chosen_model, chi2=chi2,
                   candidates=candidates, errors=errors)


def record_candidates(energy: np.ndarray, flux_row: np.ndarray, A: float, q: int, model: str = "auto",
                      floor: str = DEFAULT_FLOOR) -> list:
    kinetic = kinetic_energy_eV(energy, q)
    if floor == BACKGROUND:
        return background_candidates(kinetic, flux_row, A, model)
    f_obs = flux_to_phase_space_density(energy, flux_row, A, q)
    mask = usable_points(flux_row, f_obs, floor_flux(floor))
    if mask.sum() < MIN_POINTS_TO_FIT:
        return []
    return [replace(fit, errors=moment_errors(fit, kinetic[mask], f_obs[mask], flux_row[mask], A))
            for fit in fit_candidates(kinetic, f_obs, mask, A, model)]


_cached_fit_day = None
# The plots of a panel ask for the same day at the same time: the first one fits it, the others find it in
# the cache. simplify: other days wait too, Python would not fit two at a time anyway.
_one_fit_at_a_time = Lock()
# Bump when DayFits changes shape: cached entries live 30 days and an old pickle
# would come back without the new fields.
# 3: alphas are fitted on kinetic energy (q*E), version 2 entries hold T/q, n/q^1.5.
# 4: records are in time order with their exact time; no fit with as many parameters as points.
# 5: errors of the moments.
# 6: core and hot temperatures, errors from the number of ions, floor of 30 counts, fitted background.
_FIT_CACHE_VERSION = 6


def _make_cached_fit_day():
    from speasy.core.cache import CacheCall

    @CacheCall(cache_retention=timedelta(days=30), is_pure=True)
    def _cached(species: str, day: date, model: str, floor: str, version: int):
        return _fit_day_uncached(species, day, model, floor)

    return _cached


def fit_day(species: str, day: date, model: str = "auto", floor: str = DEFAULT_FLOOR) -> "DayFits | None":
    global _cached_fit_day
    with _one_fit_at_a_time:
        if _cached_fit_day is None:
            _cached_fit_day = _make_cached_fit_day()
        return _cached_fit_day(species, day, model, current_floor(floor), _FIT_CACHE_VERSION)
