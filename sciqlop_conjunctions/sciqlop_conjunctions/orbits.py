"""Where spacecraft are: from 3DView, or on made-up circular orbits."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

AU_KM = 1.495978707e8
STEP = 600.0
_YEAR = 365.25 * 86400


@dataclass(frozen=True)
class CircularOrbit:
    """A mock orbit around the Sun in the x-y plane, the same in every frame. `phase` is its longitude at `epoch`."""
    radius_au: float
    phase: float
    epoch: float = 0.0

    def __call__(self, times: np.ndarray, frame: str) -> np.ndarray:
        longitude = self.phase + 2 * np.pi * (times - self.epoch) / (_YEAR * self.radius_au ** 1.5)
        return self.radius_au * AU_KM * np.stack([np.cos(longitude), np.sin(longitude), 0 * longitude], axis=-1)
