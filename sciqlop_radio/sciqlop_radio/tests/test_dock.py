"""Dock tests with an injected fake RadioFetchService.

We never hit the real Fido here — the dock's contract with fetch.py is
expressed entirely through signal subscriptions, which we exercise with
a stand-in QObject that emits the same signals.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMessageBox


class FakeRow(dict):
    """Dict-backed stand-in for a Fido QueryResponseRow (column access)."""


def _erow(url, observatory="", start=""):
    return FakeRow({"url": url, "Observatory": observatory, "Start Time": start})


def _crow(url, observatory, idcode, start=""):
    return FakeRow({"url": url, "Observatory": observatory, "ID": idcode,
                    "Start Time": start})


class FakeFetchService(QObject):
    searchCompleted = Signal(list)
    searchFailed = Signal(str)
    fetchProgress = Signal(int, int)
    fetchCompleted = Signal(list, list)
    fetchFailed = Signal(str)

    def __init__(self):
        super().__init__()
        self.search_calls: list = []
        self.fetch_calls: list = []
        self._cache_dir = Path("/tmp/sciqlop_radio_test_cache")

    def search(self, query):
        self.search_calls.append(query)

    def fetch(self, rows):
        self.fetch_calls.append(list(rows))

    def wait_for_finished(self, timeout_s=5.0):
        return True


@pytest.fixture
def dock(qtbot):
    from sciqlop_radio.dock import RadioSpectraDock
    svc = FakeFetchService()
    w = RadioSpectraDock(main_window=None, fetch_service=svc)
    qtbot.addWidget(w)
    return w, svc


def _wait_plotted(qtbot, w):
    qtbot.waitUntil(lambda: w.plot_button.isEnabled(), timeout=5000)


def test_source_dropdown_populated_from_registry(dock):
    w, _ = dock
    from sciqlop_radio.sources import SOURCES
    assert w.source_combo.count() == len(SOURCES)


def test_fetch_button_builds_query_from_source(dock):
    w, svc = dock
    w.start_picker.setDateTime(_qdt(2021, 9, 1))
    w.end_picker.setDateTime(_qdt(2021, 9, 2))
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).fido_instrument:
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()
    assert svc.search_calls, "fetch button did not trigger search"
    q = svc.search_calls[-1]
    assert q.instrument
    assert q.t_start < q.t_end


def test_selecting_eovsa_disables_fetch_and_shows_message(dock):
    w, svc = dock
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "eovsa":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()
    assert not svc.search_calls, "EOVSA must not trigger a Fido search"
    assert "registration" in w.status_label.text().lower()


def test_search_results_populate_table(dock, qtbot):
    w, svc = dock
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit([_erow("https://archive/example_0.cdf", "BIR", "2021-09-07 08:00")])
    assert w.results_table.rowCount() == 1
    assert "example_0.cdf" in w._table_filename(0)
    assert w._table_station(0) == "BIR"


def test_search_drops_non_spectrogram_results(dock, qtbot):
    w, svc = dock
    rows = [
        _erow("https://archive/swaves_tds_tdsmax_20240612.txt"),
        _erow("https://archive/psp_rfs_20240612.cdf"),
        _erow("https://archive/callisto_20240612.fit.gz"),
        _erow("https://archive/something_else.bin"),
    ]
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit(rows)
    assert w.results_table.rowCount() == 2
    names = [w._table_filename(i) for i in range(w.results_table.rowCount())]
    assert not any(n.endswith(".txt") or n.endswith(".bin") for n in names)
    assert "2 non-spectrogram" in w.status_label.text()


def test_empty_results_shows_coverage_hint(dock, qtbot):
    w, svc = dock
    # pick the ILOFAR source so _current_source has an example_range
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ilofar":
            w.source_combo.setCurrentIndex(i)
            break
    w.start_picker.setDateTime(_qdt(2017, 9, 6))
    w.end_picker.setDateTime(_qdt(2017, 9, 7))
    w.fetch_button.click()        # sets _current_source = ILOFAR
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit([])   # zero rows, no error
    assert w.results_table.rowCount() == 0
    assert "2021-09-07" in w.status_label.text()


def test_search_failure_shows_status(dock, qtbot):
    w, svc = dock
    with qtbot.waitSignal(w._status_changed, timeout=1000):
        svc.searchFailed.emit("nope")
    assert "nope" in w.status_label.text()


def test_plot_selected_registers_virtual_product_and_plots_on_panel(dock, qtbot, tmp_path, monkeypatch):
    """When a fetch completes, each path → SpeasyVariable → VirtualProduct → panel.plot(vp)."""
    w, svc = dock
    p = tmp_path / "example_0.cdf"
    p.write_bytes(b"\x00")

    fake_var = MagicMock(name="speasy_variable")
    monkeypatch.setattr("sciqlop_radio.dock.open_spectrogram", lambda path: MagicMock())
    monkeypatch.setattr(
        "sciqlop_radio.dock.spectrogram_to_speasy_variable", lambda spec: fake_var
    )

    panel = MagicMock(name="panel")
    fake_vp = MagicMock(name="virtual_product")
    create_panel_calls = []
    vp_calls = []

    import sys
    import types as _types
    fake_user_api_plot = _types.ModuleType("SciQLop.user_api.plot")
    fake_user_api_plot.create_plot_panel = lambda: (create_panel_calls.append(1) or panel)
    fake_user_api_vp = _types.ModuleType("SciQLop.user_api.virtual_products")
    fake_user_api_vp.create_virtual_product = lambda *a, **kw: (vp_calls.append((a, kw)) or fake_vp)

    class _VPT:
        Spectrogram = "Spectrogram"

    fake_user_api_vp.VirtualProductType = _VPT
    monkeypatch.setitem(sys.modules, "SciQLop.user_api.plot", fake_user_api_plot)
    monkeypatch.setitem(sys.modules, "SciQLop.user_api.virtual_products", fake_user_api_vp)

    svc.fetchCompleted.emit([p], [])
    _wait_plotted(qtbot, w)

    assert len(vp_calls) == 1
    args, kwargs = vp_calls[0]
    assert args[0].startswith("radio/")
    assert args[0].endswith("/example_0")
    assert args[2] == _VPT.Spectrogram
    panel.plot.assert_called_once_with(fake_vp)


def test_station_filter_hides_other_stations(dock, qtbot):
    w, svc = dock
    rows = [
        _erow("https://a/BIR_1.fit.gz", "BIR"),
        _erow("https://a/ALMATY_1.fit.gz", "ALMATY"),
        _erow("https://a/BIR_2.fit.gz", "BIR"),
    ]
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit(rows)
    idx = w.station_filter.findText("ALMATY")
    assert idx >= 0
    w.station_filter.setCurrentIndex(idx)
    visible = [i for i in range(w.results_table.rowCount())
               if not w.results_table.isRowHidden(i)]
    assert len(visible) == 1
    assert w._table_station(visible[0]) == "ALMATY"


def test_text_filter_matches_filename(dock, qtbot):
    w, svc = dock
    rows = [_erow("https://a/BIR_1.fit.gz", "BIR"),
            _erow("https://a/ALMATY_1.fit.gz", "ALMATY")]
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit(rows)
    w.text_filter.setText("almaty")
    visible = [i for i in range(w.results_table.rowCount())
               if not w.results_table.isRowHidden(i)]
    assert len(visible) == 1
    assert "ALMATY" in w._table_filename(visible[0])


def _qdt(y, m, d):
    from PySide6.QtCore import QDateTime
    return QDateTime(y, m, d, 0, 0, 0)


def test_advanced_structured_query(dock):
    w, svc = dock
    w.advanced_group.setChecked(True)
    w.adv_instrument.setCurrentText("ILOFAR")
    w.adv_wl_min.setText("20")
    w.adv_wl_max.setText("100")
    w.start_picker.setDateTime(_qdt(2021, 9, 1))
    w.end_picker.setDateTime(_qdt(2021, 9, 10))
    w.fetch_button.click()
    q = svc.search_calls[-1]
    assert q.instrument == "ILOFAR"
    assert q.wavelength_min_mhz == 20.0
    assert q.wavelength_max_mhz == 100.0
    assert q.expect_spectrogram is True


def test_advanced_raw_query_sets_raw_and_keeps_all_rows(dock):
    w, svc = dock
    w.advanced_group.setChecked(True)
    w.adv_raw.setText("a.Time('2021-09-01','2021-09-10'), a.Instrument('ILOFAR')")
    w.fetch_button.click()
    q = svc.search_calls[-1]
    assert q.raw_attrs_text.startswith("a.Time(")
    assert q.expect_spectrogram is False


def test_advanced_instrument_resolves_to_source_for_labeling_and_hint(dock, qtbot):
    """An advanced structured query whose instrument matches a curated source
    must reuse that source — so fetched files are labeled with its key and the
    empty-results hint shows its example_range (the ILOFAR fix in advanced mode)."""
    w, svc = dock
    w.advanced_group.setChecked(True)
    w.adv_instrument.setCurrentText("ILOFAR")
    w.start_picker.setDateTime(_qdt(2017, 9, 6))
    w.end_picker.setDateTime(_qdt(2017, 9, 7))
    w.fetch_button.click()
    assert w._current_source is not None and w._current_source.key == "ilofar"
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit([])
    assert "2021-09-07" in w.status_label.text()


def test_advanced_unknown_instrument_has_no_source(dock):
    w, svc = dock
    w.advanced_group.setChecked(True)
    w.adv_instrument.setCurrentText("SOMETHING_EXOTIC")
    w.fetch_button.click()
    assert w._current_source is None


def test_curated_source_fetched_files_use_streaming_vp(dock, qtbot, tmp_path, monkeypatch):
    """A fetched eCALLISTO file registers a live stream keyed by station+focus,
    at radio/ecallisto/<station>/<focus> — not a per-file static snapshot.

    Live streams re-search/fetch/parse on every pan (continuous.py's
    _build_callback), so unlike a static snapshot they must run via
    make_rich_vp(..., out_of_process=True) -- off SciQLop's own
    process/GIL, in the remote worker -- not the bare create_virtual_product()
    the static path uses (which has no out_of_process passthrough at all)."""
    import types as _t
    w, svc = dock
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ecallisto":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()  # sets _current_source = eCALLISTO

    fn = "AUSTRALIA-ASSA_20110607_120000_01.fit.gz"
    p = tmp_path / fn
    p.write_bytes(b"\x00")
    w._download([_crow(f"http://a/{fn}", "AUSTRALIA-ASSA", "01")])
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("ecal",))
    vs_calls = []
    panel, vp_calls = _install_fake_user_api(monkeypatch, vs_calls=vs_calls)

    svc.fetchCompleted.emit([p], [])
    _wait_plotted(qtbot, w)

    assert vp_calls == [], "a live stream must not go through create_virtual_product"
    assert len(vs_calls) == 1
    args, kwargs = vs_calls[0]
    assert args[0] == "radio/e-CALLISTO/AUSTRALIA-ASSA/01"
    assert kwargs.get("out_of_process") is True
    assert kwargs["metadata"]["_depend_1"]["UNITS"] == "MHz"
    panel.plot.assert_called_once_with("radio/e-CALLISTO/AUSTRALIA-ASSA/01")


def test_ilofar_stream_reuses_preexisting_continuous_vp_by_path(qtbot, tmp_path, monkeypatch):
    """ILOFAR's per-polarisation stream vp_path ("radio/I-LOFAR/X") collides
    with the matching per-channel VP that `continuous.py` already registered
    (and passed in as `existing_vps`) at plugin load time.

    That pre-registered entry is a raw EasyProvider (`RichEasySpectrogram`),
    not a `SciQLop.user_api.virtual_products.VirtualProduct` — `panel.plot()`
    only accepts a product path (str/list/VirtualProduct), a callable or a
    SpeasyVariable, so plotting the raw provider object raises ValueError.
    The dock must plot pre-existing entries by their path string instead."""
    import types as _t
    from sciqlop_radio.dock import RadioSpectraDock

    class _NotAVirtualProduct:
        """Stands in for the EasyProvider instance continuous.py registers —
        not a str, not a list, not callable, not a VirtualProduct."""

    svc = FakeFetchService()
    w = RadioSpectraDock(main_window=None, fetch_service=svc,
                         existing_vps={"radio/I-LOFAR/X": _NotAVirtualProduct()})
    qtbot.addWidget(w)

    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ilofar":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()  # sets _current_source = ILOFAR

    fn = "20250708_170038_bst_00X.dat"
    p = tmp_path / fn
    p.write_bytes(b"\x00")
    w._download([FakeRow({"url": f"http://a/{fn}", "Observatory": "IE613",
                                "Polarisation": "X"})])
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("ilofar",))
    panel, vp_calls = _install_fake_user_api(monkeypatch)

    svc.fetchCompleted.emit([p], [])
    _wait_plotted(qtbot, w)

    assert vp_calls == [], "already-registered path must not be re-created"
    panel.plot.assert_called_once_with("radio/I-LOFAR/X")


def test_ilofar_x_and_y_polarisation_files_form_separate_streams(qtbot, tmp_path, monkeypatch):
    """The bug this guards against: fetching both polarisation files for the
    same I-LOFAR interval must produce two separate plots/streams (X, Y), not
    one merged spectrogram splicing the two channels together."""
    import types as _t
    from sciqlop_radio.dock import RadioSpectraDock

    svc = FakeFetchService()
    w = RadioSpectraDock(main_window=None, fetch_service=svc)
    qtbot.addWidget(w)

    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ilofar":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()  # sets _current_source = ILOFAR

    fn_x = "20250708_170038_bst_00X.dat"
    fn_y = "20250708_170038_bst_00Y.dat"
    px = tmp_path / fn_x
    py = tmp_path / fn_y
    px.write_bytes(b"\x00")
    py.write_bytes(b"\x00")
    w._download([
        FakeRow({"url": f"http://a/{fn_x}", "Observatory": "IE613", "Polarisation": "X"}),
        FakeRow({"url": f"http://a/{fn_y}", "Observatory": "IE613", "Polarisation": "Y"}),
    ])
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("ilofar",))
    vs_calls = []
    panel, vp_calls = _install_fake_user_api(monkeypatch, vs_calls=vs_calls)

    svc.fetchCompleted.emit([px, py], [])
    _wait_plotted(qtbot, w)

    assert vp_calls == [], "live streams must not go through create_virtual_product"
    assert {call[0][0] for call in vs_calls} == {"radio/I-LOFAR/X", "radio/I-LOFAR/Y"}
    assert all(call[1].get("out_of_process") is True for call in vs_calls)
    assert panel.plot.call_count == 2


def test_local_file_uses_static_vp(dock, qtbot, tmp_path, monkeypatch):
    """Local files (no active source) produce a static VP with a file-stem path."""
    import types as _t
    w, svc = dock

    p = tmp_path / "my_local_spec.cdf"
    p.write_bytes(b"\x00")
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("local",))
    monkeypatch.setattr("sciqlop_radio.dock.concat_variables_along_time", lambda vs: vs[0])

    panel, vp_calls = _install_fake_user_api(monkeypatch)

    svc.fetchCompleted.emit([p], [])
    _wait_plotted(qtbot, w)

    assert len(vp_calls) == 1, "local files use static create_virtual_product"


def test_ilofar_dat_filename_is_supported():
    """ILOFAR mode-357 BST files are .dat; they must not be filtered out as
    'non-spectrogram' (radiospectra parses them via Spectrogram(path))."""
    from sciqlop_radio.dock import _is_supported_filename
    assert _is_supported_filename("20210901_080729_bst_00X.dat")
    assert _is_supported_filename("20210901_080729_bst_00Y.dat")


def _install_fake_user_api(monkeypatch, vs_calls=None):
    """Fake SciQLop.user_api.{plot,virtual_products}; return (panel, vp_calls).

    `vs_calls`, if given a list, receives (args, kwargs) for each make_rich_vp(...)
    call -- the out_of_process=True path live streams use instead of
    create_virtual_product()."""
    import sys, types as _t
    if vs_calls is None:
        vs_calls = []
    panel = MagicMock(name="panel")
    vp_calls = []
    fp = _t.ModuleType("SciQLop.user_api.plot")
    fp.create_plot_panel = lambda: panel
    fv = _t.ModuleType("SciQLop.user_api.virtual_products")
    fv.create_virtual_product = lambda *a, **k: (vp_calls.append(a) or MagicMock())

    monkeypatch.setattr("sciqlop_radio.hints.make_rich_vp", lambda *a, **k: vs_calls.append((a, k)))

    class _VPT:
        Spectrogram = "Spectrogram"

    fv.VirtualProductType = _VPT
    monkeypatch.setitem(sys.modules, "SciQLop.user_api.plot", fp)
    monkeypatch.setitem(sys.modules, "SciQLop.user_api.virtual_products", fv)
    return panel, vp_calls


def test_same_frequency_files_merge_into_one_plot(dock, qtbot, tmp_path, monkeypatch):
    import types as _t
    w, svc = dock
    p1 = tmp_path / "a.cdf"; p1.write_bytes(b"\x00")
    p2 = tmp_path / "b.cdf"; p2.write_bytes(b"\x00")
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("same",))
    concat_calls = []
    monkeypatch.setattr("sciqlop_radio.dock.concat_variables_along_time",
                        lambda vs: (concat_calls.append(list(vs)) or _t.SimpleNamespace(name="merged")))
    panel, vp_calls = _install_fake_user_api(monkeypatch)

    svc.fetchCompleted.emit([p1, p2], [])
    _wait_plotted(qtbot, w)

    assert len(vp_calls) == 1, "same-frequency files must merge into one plot"
    assert len(concat_calls) == 1 and len(concat_calls[0]) == 2
    panel.plot.assert_called_once()


def test_different_frequency_files_plot_separately(dock, qtbot, tmp_path, monkeypatch):
    import types as _t
    w, svc = dock
    p1 = tmp_path / "a.cdf"; p1.write_bytes(b"\x00")
    p2 = tmp_path / "b.cdf"; p2.write_bytes(b"\x00")
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: (v.name,))  # distinct
    concat_calls = []
    monkeypatch.setattr("sciqlop_radio.dock.concat_variables_along_time",
                        lambda vs: (concat_calls.append(vs) or _t.SimpleNamespace(name="merged")))
    panel, vp_calls = _install_fake_user_api(monkeypatch)

    svc.fetchCompleted.emit([p1, p2], [])
    _wait_plotted(qtbot, w)

    assert len(vp_calls) == 2, "different-frequency files must plot separately"
    assert concat_calls == [], "no merge across different frequency grids"
    assert panel.plot.call_count == 2


def test_selected_rows_excludes_rows_hidden_by_filter(dock, qtbot):
    """Hiding a row via the filter must not leave it 'selected' for plotting.
    Select-all then filter: only the still-visible rows count as selected."""
    w, svc = dock
    rows = [
        _erow("https://a/BIR_1.fit.gz", "BIR"),
        _erow("https://a/ALMATY_1.fit.gz", "ALMATY"),
        _erow("https://a/BIR_2.fit.gz", "BIR"),
    ]
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit(rows)
    w.results_table.selectAll()                       # all 3 selected
    idx = w.station_filter.findText("ALMATY")
    w.station_filter.setCurrentIndex(idx)             # hides the 2 BIR rows
    sel = w._selected_rows()
    assert len(sel) == 1, "hidden (filtered-out) rows must not be returned as selected"
    assert sel[0]["url"].endswith("ALMATY_1.fit.gz")


def test_selected_rows_correct_objects_after_sort(dock, qtbot):
    """After sorting, _selected_rows must return the row objects at the
    selected visual positions (UserRole travels with the sorted item)."""
    w, svc = dock
    rows = [
        _erow("https://a/c.fit.gz", "C", "2021-09-03 00:00"),
        _erow("https://a/a.fit.gz", "A", "2021-09-01 00:00"),
        _erow("https://a/b.fit.gz", "B", "2021-09-02 00:00"),
    ]
    with qtbot.waitSignal(w._results_changed, timeout=1000):
        svc.searchCompleted.emit(rows)
    w.results_table.sortItems(0)                      # sort by Start Time asc
    w.results_table.selectRow(0)                      # earliest -> a.fit.gz
    sel = w._selected_rows()
    assert len(sel) == 1
    assert sel[0]["url"].endswith("a.fit.gz")


def test_ecallisto_focus_codes_stream_separately(dock, qtbot, tmp_path, monkeypatch):
    """Two focus codes (_01/_02) at the same station/time -> two distinct streams."""
    import types as _t
    w, svc = dock
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ecallisto":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()

    f1 = "BIR_20110607_120000_01.fit.gz"
    f2 = "BIR_20110607_120000_02.fit.gz"
    p1 = tmp_path / f1; p1.write_bytes(b"\x00")
    p2 = tmp_path / f2; p2.write_bytes(b"\x00")
    w._download([_crow(f"http://a/{f1}", "BIR", "01"),
                       _crow(f"http://a/{f2}", "BIR", "02")])
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: (v.name,))
    vs_calls = []
    panel, vp_calls = _install_fake_user_api(monkeypatch, vs_calls=vs_calls)

    svc.fetchCompleted.emit([p1, p2], [])
    _wait_plotted(qtbot, w)

    assert vp_calls == [], "live streams must not go through create_virtual_product"
    paths = sorted(c[0][0] for c in vs_calls)
    assert paths == ["radio/e-CALLISTO/BIR/01", "radio/e-CALLISTO/BIR/02"]
    assert all(call[1].get("out_of_process") is True for call in vs_calls)
    assert panel.plot.call_count == 2


# ---------------------------------------------------------------------------
# stream persistence (so a saved panel template survives a restart)
# ---------------------------------------------------------------------------


def test_plotting_a_stream_persists_it_for_the_next_restart(dock, qtbot, tmp_path, monkeypatch):
    """Dragging a fetched e-CALLISTO result onto a panel must remember the
    stream, not just register it in memory -- otherwise a saved panel
    template referencing it can't be reopened after SciQLop restarts."""
    import types as _t
    w, svc = dock
    w._cache_dir = tmp_path
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ecallisto":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()

    fn = "BIR_20110607_120000_59.fit.gz"
    p = tmp_path / fn
    p.write_bytes(b"\x00")
    w._download([_crow(f"http://a/{fn}", "BIR", "59")])
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: (3, 1.0, 2.0, 3.0))
    _install_fake_user_api(monkeypatch)

    svc.fetchCompleted.emit([p], [])
    _wait_plotted(qtbot, w)

    from sciqlop_radio.stream_store import load_saved_streams
    [entry] = load_saved_streams(tmp_path / "streams.json")
    assert entry.to_identity().vp_path == "radio/e-CALLISTO/BIR/59"
    assert entry.freq_signature == [3, 1.0, 2.0, 3.0]


def test_forget_streams_button_clears_the_store(dock, qtbot, tmp_path, monkeypatch):
    w, _svc = dock
    w._cache_dir = tmp_path
    from sciqlop_radio.stream_store import save_stream
    from sciqlop_radio.streams import StreamIdentity
    save_stream(tmp_path / "streams.json",
               StreamIdentity(source_key="ecallisto", instrument="eCALLISTO",
                              station="BIR", channel="59"), None)
    monkeypatch.setattr("sciqlop_radio.dock.QMessageBox.question",
                        lambda *a, **k: QMessageBox.Yes)

    w.forget_streams_button.click()

    from sciqlop_radio.stream_store import load_saved_streams
    assert load_saved_streams(tmp_path / "streams.json") == []


def test_forget_streams_button_does_nothing_without_confirmation(dock, qtbot, tmp_path, monkeypatch):
    w, _svc = dock
    w._cache_dir = tmp_path
    from sciqlop_radio.stream_store import save_stream
    from sciqlop_radio.streams import StreamIdentity
    save_stream(tmp_path / "streams.json",
               StreamIdentity(source_key="ecallisto", instrument="eCALLISTO",
                              station="BIR", channel="59"), None)
    monkeypatch.setattr("sciqlop_radio.dock.QMessageBox.question",
                        lambda *a, **k: QMessageBox.No)

    w.forget_streams_button.click()

    from sciqlop_radio.stream_store import load_saved_streams
    assert len(load_saved_streams(tmp_path / "streams.json")) == 1


def test_dominant_freq_sig_picks_majority_grid():
    import types as _t
    from sciqlop_radio import dock as D
    import sciqlop_radio.dock as Dmod
    vars_ = [_t.SimpleNamespace(g="A"), _t.SimpleNamespace(g="B"),
             _t.SimpleNamespace(g="A")]
    orig = Dmod.frequency_signature
    Dmod.frequency_signature = lambda v: (v.g,)
    try:
        assert D._dominant_freq_sig(vars_) == ("A",)
    finally:
        Dmod.frequency_signature = orig


def test_dominant_freq_sig_none_when_all_unkeyable():
    import types as _t
    from sciqlop_radio import dock as D
    import sciqlop_radio.dock as Dmod

    def _raise(v):
        raise ValueError("no freq axis")

    orig = Dmod.frequency_signature
    Dmod.frequency_signature = _raise
    try:
        assert D._dominant_freq_sig([_t.SimpleNamespace(), _t.SimpleNamespace()]) is None
    finally:
        Dmod.frequency_signature = orig


def test_ecallisto_same_station_focus_merge_into_one_stream(dock, qtbot, tmp_path, monkeypatch):
    """Same station + focus at different times -> one stream node, one plot."""
    import types as _t
    w, svc = dock
    for i in range(w.source_combo.count()):
        if w.source_combo.itemData(i).key == "ecallisto":
            w.source_combo.setCurrentIndex(i)
            break
    w.fetch_button.click()

    f1 = "BIR_20110607_120000_01.fit.gz"
    f2 = "BIR_20110607_121500_01.fit.gz"
    p1 = tmp_path / f1; p1.write_bytes(b"\x00")
    p2 = tmp_path / f2; p2.write_bytes(b"\x00")
    w._download([_crow(f"http://a/{f1}", "BIR", "01"),
                       _crow(f"http://a/{f2}", "BIR", "01")])
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("ecal",))
    vs_calls = []
    panel, vp_calls = _install_fake_user_api(monkeypatch, vs_calls=vs_calls)

    svc.fetchCompleted.emit([p1, p2], [])
    _wait_plotted(qtbot, w)

    assert vp_calls == [], "live streams must not go through create_virtual_product"
    assert [c[0][0] for c in vs_calls] == ["radio/e-CALLISTO/BIR/01"]
    assert vs_calls[0][1].get("out_of_process") is True
    assert panel.plot.call_count == 1


# ---------------------------------------------------------------------------
# busy states, errors, and searches made while files download
# ---------------------------------------------------------------------------


def _pick_source(w, key):
    w.source_combo.setCurrentIndex(next(
        i for i in range(w.source_combo.count()) if w.source_combo.itemData(i).key == key))


def _readable_files(monkeypatch, tmp_path, *names):
    import types as _t
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: _t.SimpleNamespace(name=path.name))
    monkeypatch.setattr("sciqlop_radio.dock.frequency_signature", lambda v: ("same",))
    paths = [tmp_path / name for name in names]
    for path in paths:
        path.write_bytes(b"0")
    return paths


def test_files_are_read_off_the_gui_thread(dock, qtbot, tmp_path, monkeypatch):
    import threading
    w, svc = dock
    paths = _readable_files(monkeypatch, tmp_path, "a.cdf")
    threads = []
    monkeypatch.setattr("sciqlop_radio.dock._open_and_convert",
                        lambda path: threads.append(threading.current_thread()))
    _install_fake_user_api(monkeypatch)
    svc.fetchCompleted.emit(paths, [])
    _wait_plotted(qtbot, w)
    assert threads and threads[0] is not threading.main_thread()


def test_a_search_made_during_a_download_does_not_relabel_its_files(dock, qtbot, tmp_path, monkeypatch):
    w, svc = dock
    name = "BIR_20110607_120000_59.fit.gz"
    paths = _readable_files(monkeypatch, tmp_path, name)
    vs_calls = []
    _install_fake_user_api(monkeypatch, vs_calls=vs_calls)
    _pick_source(w, "ecallisto")
    w.fetch_button.click()
    svc.searchCompleted.emit([_crow(f"http://a/{name}", "BIR", "59")])
    w.results_table.selectRow(0)
    w.plot_button.click()
    _pick_source(w, "ilofar")
    w.fetch_button.click()
    svc.fetchCompleted.emit(paths, [])
    _wait_plotted(qtbot, w)
    assert [args[0] for args, _ in vs_calls] == ["radio/e-CALLISTO/BIR/59"]


@pytest.mark.parametrize("outcome", ["searchCompleted", "searchFailed"])
def test_only_one_search_at_a_time(dock, outcome):
    w, svc = dock
    w.fetch_button.click()
    w.fetch_button.click()
    assert len(svc.search_calls) == 1 and not w.fetch_button.isEnabled()
    getattr(svc, outcome).emit([] if outcome == "searchCompleted" else "down")
    assert w.fetch_button.isEnabled()


def test_download_failures_stay_in_the_status(dock, qtbot, tmp_path, monkeypatch):
    w, svc = dock
    paths = _readable_files(monkeypatch, tmp_path, "a.cdf")
    _install_fake_user_api(monkeypatch)
    svc.fetchCompleted.emit(paths, [("b.cdf", "TimeoutError: no answer")])
    _wait_plotted(qtbot, w)
    assert "1 failed" in w.status_label.text() and "no answer" in w.status_label.text()


def test_the_status_counts_the_downloads(dock):
    w, svc = dock
    svc.fetchProgress.emit(3, 10)
    assert "3" in w.status_label.text() and "10" in w.status_label.text()


def test_the_file_dialog_offers_every_readable_format(dock, monkeypatch):
    from sciqlop_radio.dock import _SUPPORTED_EXTENSIONS
    w, _ = dock
    asked = []
    monkeypatch.setattr("sciqlop_radio.dock.QFileDialog.getOpenFileNames",
                        lambda parent, title, folder, filters: (asked.append(filters), ([], ""))[1])
    w.open_local_button.click()
    patterns = asked[0].split("(")[1].split(")")[0].split()
    assert {f"*{e}" for e in _SUPPORTED_EXTENSIONS} <= set(patterns)


@pytest.mark.parametrize("low, high", [("20", ""), ("", "80"), ("twenty", "80"), ("80", "20")])
def test_a_half_filled_frequency_range_is_not_silently_ignored(dock, low, high):
    w, svc = dock
    w.advanced_group.setChecked(True)
    w.adv_wl_min.setText(low)
    w.adv_wl_max.setText(high)
    w.fetch_button.click()
    assert not svc.search_calls and "frequency" in w.status_label.text().lower()


def test_double_click_plots_the_row(dock):
    w, svc = dock
    svc.searchCompleted.emit([_erow("https://archive/a.cdf"), _erow("https://archive/b.cdf")])
    w.results_table.selectRow(1)
    w.results_table.cellDoubleClicked.emit(1, 0)
    assert [r["url"] for r in svc.fetch_calls[-1]] == ["https://archive/b.cdf"]
