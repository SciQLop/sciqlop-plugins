"""The day of the Fit Inspector as a file other tools can read."""
import csv
from datetime import date

import numpy as np
import pytest

from sciqlop_msa.moments_export import write_moments
from sciqlop_msa.tests.test_fit_inspector import MIDNIGHT, _day


def _read(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    comments = [line for line in lines if line.startswith("#")]
    return comments, list(csv.DictReader(line for line in lines if not line.startswith("#")))


def test_each_accepted_fit_is_a_row_with_its_bounds_and_populations(tmp_path):
    day = _day()
    write_moments(tmp_path / "day.csv", day.fits, "h_plus", date(2025, 1, 8), "auto", "legacy")

    comments, rows = _read(tmp_path / "day.csv")
    fits = day.fits
    assert [row["time_utc"] for row in rows] == ["2025-01-08T00:00:00.000Z", "2025-01-08T02:00:00.000Z"]
    first = rows[0]
    assert float(first["density_cm-3"]) == pytest.approx(fits.n_tot[0], rel=1e-5)
    assert float(first["density_max"]) == pytest.approx(fits.n_tot[0] * np.exp(fits.errors["n_tot"][0]), rel=1e-5)
    assert first["model"] == fits.model[0] and float(first["core_T"]) == pytest.approx(fits.T_c[0], rel=1e-5)
    assert any("H⁺" in line for line in comments) and any("117 counts" in line for line in comments)


def test_a_value_nothing_fixes_has_open_bounds(tmp_path):
    day = _day()
    day.fits.errors["T_c"][0] = np.inf
    write_moments(tmp_path / "day.csv", day.fits, "h_plus", date(2025, 1, 8), "auto", "legacy")

    _, rows = _read(tmp_path / "day.csv")
    assert float(rows[0]["T_core_min"]) == 0 and float(rows[0]["T_core_max"]) == np.inf
