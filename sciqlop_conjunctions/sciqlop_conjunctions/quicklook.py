"""What to plot of an event: the magnetic field, speed and density of the solar wind at each spacecraft. No Qt here."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Optional

import numpy as np

from .measurements import Samples, fetch_field
from .places import Place

Covers = Callable[[str, float, float], bool]
"""(product, start, stop) -> whether it may have data then."""

UNITS = {"B": "nT", "V": "km/s", "N": "cm⁻³"}
_VELOCITIES = {"PSP_SWP_SPI_SF00_L3_MOM/VEL_RTN_SUN", "SOLO_L2_SWA-PAS-GRND-MOM/V_RTN"}  # the others only have the speed
_NAMES = {"B": "magnetic field", "V": "speed", "N": "density"}


@dataclass(frozen=True)
class Source:
    """Products of CDAWeb that are drawn together."""
    products: tuple[str, ...]
    within: float = float("inf")
    """au from the Sun; not to be used further away."""


@dataclass(frozen=True)
class Row:
    body: str
    quantity: str
    products: tuple[str, ...]
    delay: float  # s, after the reference

    @property
    def unit(self) -> str:
        return UNITS[self.quantity]

    @property
    def frame(self) -> str:
        return "GSE" if "GSE" in self.products[0] else "RTN"

    @property
    def vector(self) -> bool:
        return self.quantity == "B" or self.products[0] in _VELOCITIES

    @property
    def label(self) -> str:
        """Says the frame of the field: X and Y of GSE are opposite to R and T."""
        return f"{self.quantity} {self.frame}" if self.quantity == "B" else self.quantity

    @property
    def labels(self) -> list[str]:
        """Of what is drawn: a vector has its length, then its components."""
        axes = "XYZ" if self.frame == "GSE" else "RTN"
        return [f"|{self.quantity}|", *(f"{self.quantity}_{axis}" for axis in axes)] if self.vector else [self.quantity]


def _from(dataset: str, *variables: str, within: float = float("inf")) -> Source:
    return Source(tuple(f"{dataset}/{variable}" for variable in variables), within)


def _hourly(spacecraft: str, speed: str, density: str, **finer: Source) -> Mapping[str, tuple[Source, ...]]:
    """The hourly merged data of a spacecraft, after its finer data by quantity."""
    dataset = f"{spacecraft}_COHO1HR_MERGED_MAG_PLASMA"
    hourly = {"B": _from(dataset, "BR", "BT", "BN"), "V": _from(dataset, speed), "N": _from(dataset, density)}
    return {quantity: (finer[quantity], source) if quantity in finer else (source,) for quantity, source in hourly.items()}


_LONG = 30 * 86400.0  # s: of finer data, there would be up to a million points a month to download
_SPAN_I_SEES_THE_WIND = 0.25  # au: further, the heat shield hides most of it from SPAN-i
PRODUCTS: Mapping[str, Mapping[str, tuple[Source, ...]]] = {
    "Earth": _hourly("OMNI", "V", "N", B=_from("OMNI_HRO_1MIN", "BX_GSE", "BY_GSE", "BZ_GSE"),
                            V=_from("OMNI_HRO_1MIN", "flow_speed"), N=_from("OMNI_HRO_1MIN", "proton_density")),
    "Parker Solar Probe": _hourly(
        "PSP", "ProtonSpeed", "protonDensity", B=_from("PSP_FLD_L2_MAG_RTN_1MIN", "psp_fld_l2_mag_RTN_1min"),
        V=_from("PSP_SWP_SPI_SF00_L3_MOM", "VEL_RTN_SUN", within=_SPAN_I_SEES_THE_WIND),
        N=_from("PSP_SWP_SPI_SF00_L3_MOM", "DENS", within=_SPAN_I_SEES_THE_WIND)),
    "Solar Orbiter": _hourly("SOLO", "ProtonSpeed", "protonDensity", B=_from("SOLO_L2_MAG-RTN-NORMAL-1-MINUTE", "B_RTN"),
                                    V=_from("SOLO_L2_SWA-PAS-GRND-MOM", "V_RTN"), N=_from("SOLO_L2_SWA-PAS-GRND-MOM", "N")),
    **{name: _hourly(short, "plasmaSpeed", "plasmaDensity", B=_from(f"{short}_L2_MAGPLASMA_1M", "BFIELDRTN"),
                     V=_from(f"{short}_L2_MAGPLASMA_1M", "Vp"), N=_from(f"{short}_L2_MAGPLASMA_1M", "Np"))
       for name, short in (("Stereo-A", "STA"), ("Stereo-B", "STB"))},
    **{name: _hourly(name.upper(), "flowSpeed", "protonDensity", B=_from(f"{name.upper()}_40SEC_MAG-PLASMA", "B_R", "B_T", "B_N"),
                     V=_from(f"{name.upper()}_40SEC_MAG-PLASMA", "Vp"), N=_from(f"{name.upper()}_40SEC_MAG-PLASMA", "Np"))
       for name in ("Helios1", "Helios2")},
    "ULYSSES": _hourly("UY", "plasmaFlowSpeed", "protonDensity", B=_from("UY_1MIN_VHM", "B_RTN")),
    "Voyager_1": _hourly("VOYAGER1", "V", "protonDensity"),
    "Voyager_2": _hourly("VOYAGER2", "V", "protonDensity"),
    "Pioneer10": _hourly("PIONEER10", "flowSpeed", "protonDensity"),
    "Pioneer11": _hourly("PIONEER11", "flowSpeed", "protonDensity"),
    "ACE": {"B": (_from("AC_H0_MFI", "BGSEc"), _from("AC_H2_MFI", "BGSEc")), "V": (_from("AC_H0_SWE", "Vp"), _from("AC_H2_SWE", "Vp")),
            "N": (_from("AC_H0_SWE", "Np"), _from("AC_H2_SWE", "Np"))},
    "WIND": {"B": (_from("WI_H0_MFI", "BGSE"),), "V": (_from("WI_H1_SWE", "Proton_V_nonlin"),),
             "N": (_from("WI_H1_SWE", "Proton_Np_nonlin"),)},
}
"""By 3DView's name of the spacecraft. The sources of a quantity go from the finest to the coarsest:
the first that can be used is plotted, or the last for a long event."""


def quicklook(seen: list[Place], start: float, stop: float, covers: Covers) -> list[Row]:
    """The rows to plot for an event the reference, first of `seen`, sees from `start` to `stop`."""
    def row(place: Place, quantity: str) -> list[Row]:
        delay = 60.0 * round((place.when - seen[0].when) / 60)
        sources = PRODUCTS.get(place.body, {}).get(quantity, ())
        usable = (s for s in (sources if stop - start <= _LONG else reversed(sources))
                  if place.distance <= s.within and all(covers(p, start + delay, stop + delay) for p in s.products))
        return [Row(place.body, quantity, source.products, delay) for source in usable][:1]
    return [r for quantity in UNITS for place in seen for r in row(place, quantity)]


def unknown(seen: list[Place], rows: list[Row]) -> list[str]:
    """What has no row, in words."""
    def missing(body: str) -> list[str]:
        return [name for quantity, name in _NAMES.items() if (body, quantity) not in {(r.body, r.quantity) for r in rows}]
    lacking = {place.body: missing(place.body) for place in seen}
    return [f"{'solar wind data' if len(names) == len(_NAMES) else ' and '.join(names)} for {body}"
            for body, names in lacking.items() if names]


def data(row: Row, start: float, stop: float, fetch: Callable[[str, float, float], Optional[Samples]] = fetch_field) -> Optional[Samples]:
    """What the spacecraft measured when it saw the event, at the times of the reference; a column per label of the row."""
    found = [fetch(product, start + row.delay, stop + row.delay) for product in row.products]
    if any(samples is None for samples in found):
        return None
    components = np.hstack([values for _, values in found])
    length = [np.linalg.norm(components, axis=1, keepdims=True)] if row.vector else []
    return found[0][0] - row.delay, np.hstack([*length, components])
