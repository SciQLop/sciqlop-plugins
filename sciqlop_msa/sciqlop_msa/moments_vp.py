"""Virtual product registration for the ground-fit MSA moments."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

import numpy as np

from .moments_compute import fit_day
from .moments_errors import bounds
from .moments_fit import DEFAULT_FLOOR, FLOOR_CHOICES, MODEL_CHOICES, SPECIES_LABELS, SPECIES_MASS_TABLE

# Module level: SciQLop evaluates the callback's Annotated[...] knob annotation
# against this module's globals, a lazy import would be invisible to it.
try:
    from SciQLop.user_api.knobs import Knob
except ImportError:  # headless tests without SciQLop
    class Knob:  # type: ignore[no-redef]
        def __init__(self, **kwargs):
            pass

_MODEL_KNOB = Knob(choices=tuple(MODEL_CHOICES.items()), label="Model")
_FLOOR_KNOB = Knob(choices=tuple(FLOOR_CHOICES.items()), label="Noise floor")

FIELDS = {
    "density": ("n_tot", "cm^-3", "Density", "density"),
    "T_c": ("T_c", "eV", "T core", "core temperature"),
    "T_hot": ("T_hot", "eV", "T hot", "hot temperature"),
}

_APPROXIMATE_SPECIES = {
    "heavies": "O+ proxy (A=16, q=1) — diff_dir_en_flux_heavies sums species of different mass.",
    "total": "proton-equivalent (A=1.00728, q=1) — diff_dir_en_flux_total sums species of different mass.",
}

_registered_vps = []


def _days_between(start_dt: datetime, stop_dt: datetime):
    day = start_dt.date()
    last_day = stop_dt.date()
    while day <= last_day:
        yield day
        day += timedelta(days=1)


def _description(species: str, field: str) -> str:
    base = f"MSA {species} ground-fit {field}, from a Maxwellian+Kappa spectral fit."
    approx = _APPROXIMATE_SPECIES.get(species)
    return f"{base} Approximate: fitted assuming a {approx}" if approx else base


def product_name(species: str, field: str) -> str:
    approximate = " (approx.)" if species in _APPROXIMATE_SPECIES else ""
    return f"{SPECIES_LABELS[species]} {FIELDS[field][3]}{approximate}"


def _values(day_fits, attr: str, with_errors: bool) -> np.ndarray:
    value = getattr(day_fits, attr)
    return np.stack([value, *bounds(value, day_fits.errors[attr])], axis=1) if with_errors else value


def _make_callback(species: str, field: str, with_errors: bool = False):
    attr, unit, axis_label, _ = FIELDS[field]

    def callback(start: float, stop: float, model: Annotated[str, _MODEL_KNOB] = "auto",
                 floor: Annotated[str, _FLOOR_KNOB] = DEFAULT_FLOOR):
        from speasy.products import SpeasyVariable, VariableTimeAxis, DataContainer

        start_dt = datetime.fromtimestamp(float(start), tz=timezone.utc)
        stop_dt = datetime.fromtimestamp(float(stop), tz=timezone.utc)

        times, values = [], []
        for day in _days_between(start_dt, stop_dt):
            day_fits = fit_day(species, day, model, floor)
            if day_fits is None:
                continue
            times.append(day_fits.time)
            values.append(_values(day_fits, attr, with_errors))

        if not times:
            return None

        time = np.concatenate(times)
        value = np.concatenate(values)
        order = np.argsort(time)
        time, value = time[order], value[order]

        keep = (time >= float(start)) & (time <= float(stop))
        time, value = time[keep], value[keep]
        if len(time) == 0:
            return None

        return SpeasyVariable(
            axes=[VariableTimeAxis(values=(time * 1e9).astype("int64").astype("datetime64[ns]"))],
            values=DataContainer(
                values=value,
                meta={
                    "UNITS": unit,
                    "LABLAXIS": axis_label,
                    "SCALETYP": "log",
                    "CATDESC": _description(species, field),
                },
                is_time_dependent=True,
            ),
        )

    return callback


def register_moments_vps() -> list:
    from SciQLop.user_api.virtual_products import create_virtual_product, VirtualProductType

    for species in SPECIES_MASS_TABLE:
        for field in FIELDS:
            name, path = product_name(species, field), f"msa/moments_fit/{species}/{field}"
            _registered_vps.append(create_virtual_product(
                path=path,
                callback=_make_callback(species, field),
                product_type=VirtualProductType.Scalar,
                labels=[name],
                cachable=True,
                display_name=name,
            ))
            _registered_vps.append(create_virtual_product(
                path=f"{path}_errors",
                callback=_make_callback(species, field, with_errors=True),
                product_type=VirtualProductType.Vector,
                labels=[name, "Lower bound", "Upper bound"],
                cachable=True,
                display_name=f"{name} with errors",
            ))
    return _registered_vps
