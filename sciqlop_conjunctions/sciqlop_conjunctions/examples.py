"""Searches offered to someone who opens the panel for the first time."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .cme import SAME_CME
from .conditions import PARKER_CONNECTION, RADIAL_ALIGNMENT, REFERENCE_SUN_DISTANCE, SAME_PLASMA
from .model import Search
from .same_source import SAME_SOURCE


@dataclass(frozen=True)
class Example:
    text: str
    search: Search
    measured_wind: bool = False


def examples(now: datetime) -> list[Example]:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [
        Example("Parker and Solar Orbiter in the same plasma, autumn 2020",
                Search(name="example", reference="Parker Solar Probe", partners=("Solar Orbiter",), start="2020-09-01", stop="2020-11-01",
                       conditions=[{"id": SAME_PLASMA.id, "params": {"wind_speed": 300, "wind_speed_max": 600}}]), measured_wind=True),
        Example("Wind from the same source at Parker and Solar Orbiter, 2021 and 2022",
                Search(name="example", reference="Parker Solar Probe", partners=("Solar Orbiter",), start="2021-01-01", stop="2023-01-01",
                       conditions=[{"id": SAME_SOURCE.id}, {"id": REFERENCE_SUN_DISTANCE.id, "limit": {"max": 0.25}}]), measured_wind=True),
        Example("Magnetically connected to the Earth, early 2021",
                Search(name="example", reference="Earth", partners=("Parker Solar Probe", "Solar Orbiter", "Stereo-A"),
                       start="2021-01-01", stop="2021-06-01", conditions=[{"id": PARKER_CONNECTION.id}]), measured_wind=True),
        Example("CMEs seen by Solar Orbiter, then near the Earth, 2021 to 2023",
                Search(name="example", reference="Solar Orbiter", partners=("WIND",), start="2021-01-01", stop="2024-01-01",
                       conditions=[{"id": SAME_CME.id}])),
        Example("Aligned with JUICE in the coming year",
                Search(name="example", reference="JUICE", partners=("Parker Solar Probe", "Solar Orbiter", "Stereo-A"),
                       start=today, stop=today + timedelta(days=365), conditions=[{"id": RADIAL_ALIGNMENT.id}]))]
