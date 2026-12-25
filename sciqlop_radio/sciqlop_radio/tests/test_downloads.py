"""What happens when downloads or searches fail, in the panel and in the live streams."""
from __future__ import annotations

import sys
import threading
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROWS = [{"url": f"https://archive/{name}.fit.gz", "Observatory": "BIR", "ID": "01"} for name in "abc"]


class FakeFido:
    """Writes one file per row; `broken` maps a file's stem to the error it gives."""

    def __init__(self, broken=(), swallowed=(), during=lambda path: None):
        self.broken, self.swallowed, self.during = broken, swallowed, during

    def fetch(self, row, path, **_):
        name = row["url"].rsplit("/", 1)[-1]
        stem = name.split(".")[0]
        target = Path(path.format(file=name))
        self.during(target)
        if stem in self.broken:
            raise OSError("archive is down")
        if stem in self.swallowed:  # parfive reports, does not raise
            return _Results([], [types.SimpleNamespace(exception=TimeoutError("no answer"))])
        target.write_bytes(b"data")
        return _Results([str(target)], [])


class _Results(list):
    def __init__(self, paths, errors):
        super().__init__(paths)
        self.errors = errors


@pytest.fixture
def fido(monkeypatch):
    from sciqlop_radio import fetch
    monkeypatch.setattr(fetch, "_downloader", lambda timeout_s: None)
    net = types.ModuleType("sunpy.net")
    monkeypatch.setitem(sys.modules, "sunpy.net", net)

    def install(**kwargs):
        net.Fido = FakeFido(**kwargs)
    install()
    return install


def _download(tmp_path, **kwargs):
    from sciqlop_radio.fetch import download_rows
    return download_rows(ROWS, tmp_path, timeout_s=5, parallel=2, **kwargs)


def test_one_failing_file_does_not_lose_the_others(fido, tmp_path):
    fido(broken="b")
    paths, failures = _download(tmp_path)
    assert [p.name for p in paths] == ["a.fit.gz", "c.fit.gz"]
    assert failures == [("b.fit.gz", "OSError: archive is down")]


def test_an_error_the_downloader_only_reports_is_not_lost(fido, tmp_path):
    fido(swallowed="c")
    _, failures = _download(tmp_path)
    assert failures == [("c.fit.gz", "TimeoutError: no answer")]


def test_an_unfinished_file_never_has_the_final_name(fido, tmp_path):
    seen = []
    fido(during=lambda target: seen.append(target))
    paths, _ = _download(tmp_path)
    assert not {p.resolve() for p in seen} & {p.resolve() for p in paths}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.fit.gz", "b.fit.gz", "c.fit.gz"]


def test_files_already_there_are_not_downloaded_again(fido, tmp_path):
    (tmp_path / "a.fit.gz").write_bytes(b"old")
    seen = []
    fido(during=lambda target: seen.append(target.name))
    paths, _ = _download(tmp_path)
    assert sorted(seen) == ["b.fit.gz", "c.fit.gz"] and len(paths) == 3
    assert (tmp_path / "a.fit.gz").read_bytes() == b"old"


def test_files_are_downloaded_in_parallel(fido, tmp_path):
    together = threading.Barrier(2, timeout=5)
    fido(during=lambda target: together.wait() if target.name[0] in "ab" else None)
    paths, failures = _download(tmp_path)
    assert len(paths) == 3 and not failures


def test_progress_is_told_after_each_file(fido, tmp_path):
    seen = []
    _download(tmp_path, on_progress=lambda done, total: seen.append((done, total)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_the_timeout_is_a_silence_not_a_total():
    pytest.importorskip("parfive")
    from sciqlop_radio.fetch import _downloader
    timeouts = _downloader(17).config.timeouts
    assert timeouts.sock_read == 17 and timeouts.sock_connect == 17 and not timeouts.total


def _stream(tmp_path, open_and_convert=lambda path: None):
    from sciqlop_radio.continuous import ContinuousSource, _build_callback
    source = ContinuousSource(vp_path="radio/x", label="x", attrs_factory=lambda: [])
    return _build_callback(source, tmp_path, open_and_convert)


def test_a_failed_search_is_shown_and_not_remembered_as_an_empty_day(monkeypatch, tmp_path):
    from sciqlop_radio import continuous as C

    class Response(list):
        errors = [ConnectionError("archive is down")]

    net = types.ModuleType("sunpy.net")
    net.Fido = types.SimpleNamespace(search=lambda *a: Response())
    net.attrs = types.SimpleNamespace(Time=lambda *a: a)
    radiospectra = types.ModuleType("radiospectra")
    radiospectra.net = types.ModuleType("radiospectra.net")
    for name, module in {"sunpy.net": net, "radiospectra": radiospectra,
                         "radiospectra.net": radiospectra.net}.items():
        monkeypatch.setitem(sys.modules, name, module)
    remembered = []
    monkeypatch.setattr("speasy.core.cache.get_item", lambda key: None)
    monkeypatch.setattr("speasy.core.cache.add_item", lambda *a: remembered.append(a))
    with pytest.raises(RuntimeError, match="archive is down"):
        _stream(tmp_path)(0.0, 100.0)
    assert remembered == []


def test_a_stream_whose_downloads_all_fail_says_why(monkeypatch, fido, tmp_path):
    from sciqlop_radio import continuous as C
    fido(broken="abc")
    monkeypatch.setattr(C, "_search_rows_for_window", lambda *a: ROWS)
    with pytest.raises(RuntimeError, match="archive is down"):
        _stream(tmp_path)(0.0, 100.0)


def test_a_stream_whose_files_cannot_be_read_says_why(monkeypatch, fido, tmp_path):
    from sciqlop_radio import continuous as C

    def broken(path):
        raise ValueError("not a spectrogram")
    monkeypatch.setattr(C, "_search_rows_for_window", lambda *a: ROWS)
    with pytest.raises(RuntimeError, match="not a spectrogram"):
        _stream(tmp_path, broken)(0.0, 100.0)


@pytest.mark.parametrize("age_days, longest_s", [(0, 900), (1, 900), (30, 6 * 3600)])
def test_a_day_still_being_filled_is_looked_up_again_soon(monkeypatch, tmp_path, age_days, longest_s):
    from sciqlop_radio import continuous as C
    kept = []
    monkeypatch.setattr("speasy.core.cache.get_item", lambda key: None)
    monkeypatch.setattr("speasy.core.cache.add_item", lambda key, rows, ttl: kept.append(ttl))
    monkeypatch.setattr(C, "_fido_search", lambda *a: [])
    day = datetime.now(tz=timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    source = C.ContinuousSource(vp_path="radio/x", label="x", attrs_factory=lambda: [])
    C._fido_search_day_cached(day - timedelta(days=age_days), source, tmp_path)
    assert kept[0] <= longest_s and (longest_s == 900 or kept[0] > 900)
