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

import numpy as np

from .moments_errors import MOMENTS, moment_errors
from .moments_fit import (SPECIES_MASS_TABLE, accepted_fit, chi2_limit, fit_candidates,
                          flux_to_phase_space_density, kinetic_energy_eV, noise_floor, poisson_sigma,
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
    T_eff: np.ndarray
    model: np.ndarray
    chi2: np.ndarray
    candidates: list
    errors: dict


def _fit_day_uncached(species: str, day: date, model: str = "auto", floor: str = "legacy") -> "DayFits | None":
    spectra = fetch_day(species, day)
    if spectra is None:
        return None

    A, q = SPECIES_MASS_TABLE[species]
    n = len(spectra.time)
    n_tot = np.full(n, np.nan)
    T_c = np.full(n, np.nan)
    T_eff = np.full(n, np.nan)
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
        T_eff[i] = result.T_eff
        chosen_model[i] = result.model
        chi2[i] = result.chi2
        for name in MOMENTS:
            errors[name][i] = result.errors[name]

    return DayFits(time=spectra.time, n_tot=n_tot, T_c=T_c, T_eff=T_eff, model=chosen_model, chi2=chi2,
                   candidates=candidates, errors=errors)


def record_candidates(energy: np.ndarray, flux_row: np.ndarray, A: float, q: int, model: str = "auto",
                      floor: str = "legacy") -> list:
    f_obs = flux_to_phase_space_density(energy, flux_row, A, q)
    floor_flux, weighted = noise_floor(floor)
    mask = usable_points(flux_row, f_obs, floor_flux)
    if mask.sum() < MIN_POINTS_TO_FIT:
        return []
    sigma = poisson_sigma(flux_row) if weighted else None
    kinetic = kinetic_energy_eV(energy, q)
    return [replace(fit, errors=moment_errors(fit, kinetic[mask], f_obs[mask], flux_row[mask], A, weighted))
            for fit in fit_candidates(kinetic, f_obs, mask, A, model, sigma)]


_cached_fit_day = None
# Bump when DayFits changes shape: cached entries live 30 days and an old pickle
# would come back without the new fields.
# 3: alphas are fitted on kinetic energy (q*E), version 2 entries hold T/q, n/q^1.5.
# 4: records are in time order with their exact time; no fit with as many parameters as points.
# 5: errors of the moments.
_FIT_CACHE_VERSION = 5


def _make_cached_fit_day():
    from speasy.core.cache import CacheCall

    @CacheCall(cache_retention=timedelta(days=30), is_pure=True)
    def _cached(species: str, day: date, model: str, floor: str, version: int):
        return _fit_day_uncached(species, day, model, floor)

    return _cached


def fit_day(species: str, day: date, model: str = "auto", floor: str = "legacy") -> "DayFits | None":
    global _cached_fit_day
    if _cached_fit_day is None:
        _cached_fit_day = _make_cached_fit_day()
    return _cached_fit_day(species, day, model, floor, _FIT_CACHE_VERSION)
