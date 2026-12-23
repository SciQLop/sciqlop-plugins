"""Where spacecraft are: from 3DView, or on made-up circular orbits."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import get_close_matches
from functools import partial
from os.path import commonprefix
from typing import Callable, Iterable, Mapping, Optional

import numpy as np

from .model import ConjunctionError, InvalidSearch, OrbitError, OrbitLike, as_utc

AU_KM = 1.495978707e8
STEP = 600.0
CHUNK = 30 * 86400.0
_YEAR = 365.25 * 86400

Samples = tuple[np.ndarray, np.ndarray]
"""Epoch seconds, and (n, 3) positions in km."""
Fetch = Callable[[str, float, float, str], Optional[Samples]]
"""(body, start, stop, frame) -> samples, or None when there is nothing."""

_NO_SAMPLES: Samples = (np.empty(0), np.empty((0, 3)))


@dataclass(frozen=True)
class CircularOrbit:
    """A mock orbit around the Sun in the x-y plane, the same in every frame. `phase` is its longitude at `epoch`."""
    radius_au: float
    phase: float
    epoch: float = 0.0

    def __call__(self, times: np.ndarray, frame: str) -> np.ndarray:
        longitude = self.phase + 2 * np.pi * (times - self.epoch) / (_YEAR * self.radius_au ** 1.5)
        return self.radius_au * AU_KM * np.stack([np.cos(longitude), np.sin(longitude), 0 * longitude], axis=-1)


def _spacing(sampled: np.ndarray) -> float:
    return float(np.median(np.diff(sampled))) if len(sampled) > 1 else np.nan


def _in_a_gap(times: np.ndarray, sampled: np.ndarray, spacing: float) -> np.ndarray:
    after = np.clip(np.searchsorted(sampled, times), 1, len(sampled) - 1)
    return sampled[after] - sampled[after - 1] > 2 * spacing


def interpolate(times: np.ndarray, samples: Samples, spacing: Optional[float] = None) -> np.ndarray:
    """Straight lines between samples; NaN outside them and inside their gaps.

    One missing sample is not a gap: in 20 minutes the line is at most 0.01 degree off, even close to the Sun."""
    sampled, positions = samples
    if len(sampled) < 2:
        return np.full((len(times), 3), np.nan)
    interpolated = np.stack([np.interp(times, sampled, axis, left=np.nan, right=np.nan) for axis in positions.T], axis=-1)
    interpolated[_in_a_gap(times, sampled, _spacing(sampled) if spacing is None else spacing)] = np.nan
    return interpolated


def _merged(chunks: list[Samples]) -> Samples:
    times, first = np.unique(np.concatenate([t for t, _ in chunks]), return_index=True)
    return times, np.concatenate([p for _, p in chunks])[first]


@dataclass(frozen=True)
class _Track:
    """An orbit over the chunks first..last, ready to interpolate."""
    first: int
    last: int
    samples: Samples
    spacing: float


def _utc(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


def _epoch(iso: str) -> float:
    return as_utc(datetime.fromisoformat(iso.replace("Z", "+00:00"))).timestamp()


def fetch_3dview(body: str, start: float, stop: float, frame: str) -> Optional[Samples]:
    import speasy
    orbit = speasy.get_data(f"cdpp3dview/{body}", _utc(start), _utc(stop), coordinate_frame=frame,
                            sampling=str(int(STEP)))
    if orbit is None:
        return None
    if orbit.unit != "km":
        raise OrbitError(body, f"3DView gave positions in {orbit.unit!r}, not km")
    return orbit.time.astype("datetime64[ns]").astype("int64") / 1e9, np.asarray(orbit.values, dtype=np.float64)


def bodies_3dview() -> dict[str, tuple[float, float]]:
    """What 3DView can locate, and when."""
    import speasy
    provider = getattr(speasy.inventories.flat_inventories, "cdpp3dview", None)
    if provider is None or not provider.parameters:
        raise ConjunctionError("Speasy has no 3DView orbits: the server was down when Speasy started, or 3DView is "
                               "disabled in Speasy's configuration. speasy.update_inventories() tries again")
    return {i.spz_uid(): (_epoch(i.start_date), _epoch(i.stop_date))
            for i in provider.parameters.values() if not i.spz_uid().startswith("Transforms/")}


def _simplified(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


def _words_left(short: str, words: list[str]) -> Optional[int]:
    """How many words an abbreviation leaves out at the end, or None if it isn't one.

    An abbreviation is made of the beginnings of the first words: PSP, SolO and Parker are."""
    if not short:
        return len(words)
    if not words:
        return None
    starts = range(1, len(commonprefix([short, words[0]])) + 1)
    left = [n for n in (_words_left(short[i:], words[1:]) for i in starts) if n is not None]
    return min(left, default=None)


def _abbreviated_by(short: str, known: Iterable[str]) -> list[str]:
    left = {name: _words_left(short, re.findall(r"[a-z0-9]+", name.lower())) for name in known}
    return sorted((name for name, n in left.items() if n is not None), key=left.get)


def _hints(name: str, known: Iterable[str]) -> list[str]:
    """Known names it may stand for, the most likely first."""
    by_simplified = {_simplified(k): k for k in known}
    short = _simplified(name)
    if short in by_simplified:
        return [by_simplified[short]]
    close = (by_simplified[s] for s in get_close_matches(short, by_simplified, n=3))
    return list(dict.fromkeys((*_abbreviated_by(short, known), *close)))[:3] if short else []


def unknown_body(name: str, known: Iterable[str]) -> InvalidSearch:
    hints = _hints(name, known)
    hint = f"did you mean {' or '.join(hints)}?" if hints else "see bodies() for the ones it has"
    return InvalidSearch(f"3DView has no spacecraft or body named {name!r}: {hint}")


class ThreeDViewOrbits:
    """Gives the orbit of a body. An orbit fetches the chunks it needs, once, and keeps them."""

    def __init__(self, fetch: Fetch = fetch_3dview, coverage: Optional[Mapping[str, tuple[float, float]]] = None,
                 on_chunk: Callable[[], None] = lambda: None):
        self.warnings: list[str] = []
        self._fetch = fetch
        self._coverage = bodies_3dview() if coverage is None else coverage
        self._on_chunk = on_chunk
        self._chunks: dict[tuple[str, str, int], Samples] = {}
        self._tracks: dict[tuple[str, str], _Track] = {}
        self._warned: set[str] = set()

    def __call__(self, body: str) -> OrbitLike:
        if body not in self._coverage:
            raise unknown_body(body, self._coverage)
        return partial(self._positions, body)

    def _positions(self, body: str, times: np.ndarray, frame: str) -> np.ndarray:
        known = times[np.isfinite(times)]
        if len(known) == 0:
            return np.full((len(times), 3), np.nan)
        track = self._track(body, frame, int(known.min() // CHUNK), int((known.max() + STEP) // CHUNK))
        self._warn_if_coarse(body, track.spacing)
        return interpolate(times, track.samples, track.spacing)

    def _track(self, body: str, frame: str, first: int, last: int) -> _Track:
        """Merged once and kept: sorting blocks the other threads, and so the window, and conditions ask many times."""
        kept = self._tracks.get((body, frame))
        if kept is None or first < kept.first or last > kept.last:
            samples = _merged([self._chunk(body, frame, i) for i in range(first, last + 1)])
            kept = self._tracks[body, frame] = _Track(first, last, samples, _spacing(samples[0]))
        return kept

    def _chunk(self, body: str, frame: str, index: int) -> Samples:
        key = (body, frame, index)
        if key not in self._chunks:
            covered_from, covered_to = self._coverage[body]
            start, stop = max(index * CHUNK, covered_from), min((index + 1) * CHUNK, covered_to)
            self._chunks[key] = self._download(body, start, stop, frame) if start < stop else _NO_SAMPLES
        return self._chunks[key]

    def _download(self, body: str, start: float, stop: float, frame: str) -> Samples:
        try:
            samples = self._fetch(body, start, stop, frame)
        except OrbitError:
            raise
        except Exception as e:
            raise OrbitError(body, str(e)) from e
        self._on_chunk()
        return _NO_SAMPLES if samples is None else samples

    def _warn_if_coarse(self, body: str, spacing: float) -> None:
        if body not in self._warned and spacing > 1.5 * STEP:
            self._warned.add(body)
            self.warnings.append(f"{body}: 3DView gave one position every {spacing / 60:.0f} min instead of "
                                 f"{STEP / 60:.0f}: short events may be missed")
