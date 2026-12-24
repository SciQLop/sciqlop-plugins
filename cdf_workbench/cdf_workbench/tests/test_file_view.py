"""Tests for the CdfFileView plottability heuristics."""
import pytest
import pycdfpp

pytest.importorskip("SciQLopPlots")

from cdf_workbench.file_view import _is_plottable
from cdf_workbench.tree_model import VariableInfo


def _info(shape, display_type="", cdf_type=pycdfpp.DataType.CDF_FLOAT):
    return VariableInfo(name="v", shape=shape, cdf_type=cdf_type, var_type="data", display_type=display_type)


def test_1d_plottable():
    assert _is_plottable(_info((100,)))


def test_2d_small_plottable():
    assert _is_plottable(_info((100, 3)))


def test_2d_spectrogram_plottable():
    assert _is_plottable(_info((24, 16384), display_type="spectrogram"))


def test_2d_huge_component_axis_not_plottable():
    """A (24, 16384) array without spectrogram hint would try to draw 16384
    lines and freeze the UI — it must not be considered plottable."""
    assert not _is_plottable(_info((24, 16384)))


def test_3d_is_plotted_reduced_to_a_spectrogram_never_as_lines():
    from cdf_workbench.reduce import default_modes, reduced_info
    info = _info((24, 3, 16384))
    assert _is_plottable(info)
    assert reduced_info(info, default_modes(info)).display_type == "spectrogram"


def test_3d_with_an_empty_dimension_is_not_plottable():
    assert not _is_plottable(_info((24, 0, 16)))


def test_text_depend_1_gives_labels_not_a_y_axis(qtbot):
    """ACE BGSEc: DEPEND_1 points to a CDF_CHAR variable of component names."""
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView

    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones((4, 3), dtype=np.float32))
    cdf.add_variable("cartesian", values=np.array([b"x_component", b"y_component", b"z_component"]),
                     is_nrv=True)
    cdf["B"].add_attribute("VAR_TYPE", "data")
    cdf["B"].add_attribute("DEPEND_1", "cartesian")
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)

    bundle = view._read_bundle(view._tree_model.variable_info("B"))

    assert bundle.depend_1 is None
    assert bundle.hints.component_labels == ["x_component", "y_component", "z_component"]
    view.release()


@pytest.mark.parametrize("time_type", [pycdfpp.DataType.CDF_TIME_TT2000, pycdfpp.DataType.CDF_EPOCH,
                                       pycdfpp.DataType.CDF_EPOCH16])
def test_quality_analysis_handles_every_epoch_type(time_type):
    import numpy as np
    from cdf_workbench.document import from_cdf
    from cdf_workbench.file_view import AnalysisWorker
    from cdf_workbench.tree_model import CdfTreeModel

    seconds = np.array([0, 1, 2, 3, 10, 11], dtype="timedelta64[s]")
    cdf = pycdfpp.CDF()
    cdf.add_variable("Epoch", values=np.datetime64("2020-01-01", "ns") + seconds, data_type=time_type)
    cdf.add_variable("B", values=np.arange(6.0))
    cdf["B"].add_attribute("DEPEND_0", "Epoch")
    doc = from_cdf(cdf)
    worker = AnalysisWorker(doc, {"B": CdfTreeModel(doc).variable_info("B")})
    reports = []
    worker.quality_ready.connect(lambda name, report: reports.append(report))

    worker.run()

    assert [r.epoch_gaps for r in reports] == [1]


def test_quality_analysis_handles_a_numeric_depend_0():
    import numpy as np
    from cdf_workbench.document import from_cdf
    from cdf_workbench.file_view import AnalysisWorker
    from cdf_workbench.tree_model import CdfTreeModel

    cdf = pycdfpp.CDF()
    cdf.add_variable("t", values=np.array([0.0, 1, 2, 3, 10, 11]))
    cdf.add_variable("B", values=np.arange(6.0))
    cdf["B"].add_attribute("DEPEND_0", "t")
    doc = from_cdf(cdf)
    worker = AnalysisWorker(doc, {"B": CdfTreeModel(doc).variable_info("B")})
    reports = []
    worker.quality_ready.connect(lambda name, report: reports.append(report))

    worker.run()

    assert [r.epoch_gaps for r in reports] == [1]



def test_labels_follow_columns_when_depend_1_is_flipped(qtbot):
    """_make_ascending reverses a descending DEPEND_1 and the data columns; labels must follow."""
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView

    cdf = pycdfpp.CDF()
    cdf.add_variable("F", values=np.array([[3.0, 2.0, 1.0]] * 4))
    cdf.add_variable("E", values=np.array([300.0, 200.0, 100.0]), is_nrv=True)
    cdf.add_variable("labels", values=np.array([b"high", b"mid", b"low"]), is_nrv=True)
    cdf["F"].add_attribute("DEPEND_1", "E")
    cdf["F"].add_attribute("LABL_PTR_1", "labels")
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)

    bundle = view._read_bundle(view._tree_model.variable_info("F"))

    assert list(bundle.depend_1.ravel()) == [100.0, 200.0, 300.0]
    assert list(bundle.values[0]) == [1.0, 2.0, 3.0]
    assert bundle.hints.component_labels == ["low", "mid", "high"]
    view.release()


@pytest.fixture
def dist_view(qtbot):
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView

    cdf = pycdfpp.CDF()
    epochs = np.datetime64("2020-01-01", "ns") + np.arange(3).astype("timedelta64[s]")
    cdf.add_variable("Epoch", values=epochs, data_type=pycdfpp.DataType.CDF_TIME_TT2000)
    cdf.add_variable("phi", values=np.array([0.0, 180.0], dtype=np.float32), is_nrv=True)
    cdf.add_variable("theta", values=np.array([30.0, 90.0, 150.0], dtype=np.float32), is_nrv=True)
    cdf.add_variable("energy", values=np.array([10.0, 100.0, 1000.0, 10000.0], dtype=np.float32), is_nrv=True)
    cdf["energy"].add_attribute("SCALETYP", "log")
    cdf["energy"].add_attribute("UNITS", "eV")
    cdf.add_variable("dist", values=np.ones((3, 2, 3, 4), dtype=np.float32))
    for name, value in (("VAR_TYPE", "data"), ("DEPEND_0", "Epoch"), ("DEPEND_1", "phi"),
                        ("DEPEND_2", "theta"), ("DEPEND_3", "energy"), ("DISPLAY_TYPE", "spectrogram"),
                        ("SCALETYP", "log")):
        cdf["dist"].add_attribute(name, value)
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)
    yield view
    view.release()


def test_distribution_defaults_to_the_omnidirectional_energy_spectrogram(dist_view):
    info = dist_view._tree_model.variable_info("dist")
    assert _is_plottable(info)

    bundle = dist_view._read_bundle(info)

    assert bundle.is_time_axis and bundle.is_spectrogram
    assert bundle.values.shape == (3, 4)
    assert bundle.values[0, 0] == 6.0
    assert list(bundle.depend_1.ravel()) == [10.0, 100.0, 1000.0, 10000.0]
    assert bundle.hints.y2.scale == "log"


def test_axis_bar_offers_one_menu_per_dimension(dist_view):
    from cdf_workbench.reduce import PLOT
    info = dist_view._tree_model.variable_info("dist")

    dist_view._update_preview(info)
    assert dist_view._axis_bar.titles() == ["phi", "theta", "energy"]
    assert dist_view._axis_bar.choices(0) == ["plot", "sum", "mean", "= 0", "= 180"]

    dist_view._axis_bar.select(0, PLOT)

    bundle = dist_view._read_bundle(info)
    assert bundle.values.shape == (3, 2)
    assert list(bundle.depend_1.ravel()) == [0.0, 180.0]
    assert bundle.values[0, 0] == 12.0


def _bundle(values, depend_1=None, display_type="line", y_scale=None, y2_scale=None):
    import numpy as np
    from SciQLop.core.plot_hints import AxisHints, PlotHints
    from cdf_workbench.file_view import PlotBundle
    hints = PlotHints(display_type=display_type, y=AxisHints(scale=y_scale), y2=AxisHints(scale=y2_scale))
    values = np.asarray(values, dtype=np.float64)
    return PlotBundle(x=np.arange(len(values), dtype=np.float64), values=values,
                      depend_1=None if depend_1 is None else np.asarray(depend_1, dtype=np.float64),
                      hints=hints, is_time_axis=False)


def test_y_scale_comes_from_the_line_hints_or_defaults_to_linear():
    assert _bundle([1.0, 2.0], y_scale="log").y_scale == "log"
    assert _bundle([1.0, 2.0]).y_scale == "linear"


def test_spectrogram_y_scale_comes_from_depend_1():
    spectro = _bundle([[1.0, 2.0]], depend_1=[10.0, 100.0], display_type="spectrogram", y2_scale="log")
    assert spectro.y_scale == "log"


def test_log_line_hides_values_that_are_not_positive():
    import numpy as np
    logged = _bundle([-1.0, 0.0, 5.0]).with_y_scale("log")

    assert logged.hints.y.scale == "log"
    assert np.isnan(logged.values[:2]).all() and logged.values[2] == 5.0


def test_spectrogram_with_non_positive_bins_cannot_use_log():
    azimuth = _bundle([[1.0, 2.0, 3.0]], depend_1=[0.0, 120.0, 240.0], display_type="spectrogram")
    energy = _bundle([[1.0, 2.0, 3.0]], depend_1=[10.0, 100.0, 1000.0], display_type="spectrogram")
    assert not azimuth.log_y_allowed
    assert energy.log_y_allowed
    assert energy.with_y_scale("log").hints.y2.scale == "log"


def test_log_y_checkbox_overrides_the_scale_and_survives_axis_mode_changes(dist_view):
    from cdf_workbench.reduce import SUM
    info = dist_view._tree_model.variable_info("dist")
    dist_view._update_preview(info)
    assert dist_view._log_y.isChecked()

    dist_view._log_y.click()
    assert dist_view._read_bundle(info).y_scale == "linear"

    dist_view._axis_bar.select(0, SUM)
    assert not dist_view._log_y.isChecked()
    assert dist_view._read_bundle(info).y_scale == "linear"


def test_log_y_checkbox_is_disabled_for_azimuth_bins(dist_view):
    from cdf_workbench.reduce import PLOT
    info = dist_view._tree_model.variable_info("dist")
    dist_view._update_preview(info)

    dist_view._axis_bar.select(0, PLOT)

    assert not dist_view._log_y.isEnabled()
    assert not dist_view._log_y.isChecked()


def test_preview_explains_a_variable_too_big_for_memory(dist_view, monkeypatch):
    import cdf_workbench.file_view as file_view
    monkeypatch.setattr(file_view, "available_memory", lambda: 10)
    info = dist_view._tree_model.variable_info("dist")

    dist_view._update_preview(info)

    assert "needs" in dist_view._preview_message.text()
    assert not dist_view._preview_message.isHidden()


def test_preview_message_is_hidden_after_a_good_preview(dist_view):
    info = dist_view._tree_model.variable_info("dist")
    dist_view._update_preview(info)
    assert dist_view._preview_message.isHidden()


@pytest.fixture
def b_view(qtbot):
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    cdf.add_attribute("Project", ["ISTP"])
    cdf.add_variable("B", values=np.ones(3))
    cdf["B"].add_attribute("VAR_TYPE", "data")
    cdf["B"].add_attribute("UNITS", "nT")
    cdf["B"].add_attribute("CATDESC", "field")
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)
    view.select_variable("B")
    yield view
    view.release()


def test_editing_a_variable_attribute_updates_document_and_inspector(b_view, monkeypatch):
    monkeypatch.setattr(b_view, "_ask_attribute", lambda *args: ("UNITS", [pycdfpp.DataType.CDF_CHAR], ["pT"]))

    b_view._inspector.edit_attribute.emit("B", "UNITS")

    assert b_view.session.document["B"].attributes["UNITS"].value == "pT"
    assert b_view._tree_model.variable_info("B").units == "pT"
    assert b_view._inspector.current_variable == "B"


def test_deleting_and_undoing_a_variable_attribute(b_view):
    b_view._inspector.delete_attribute.emit("B", "CATDESC")
    assert "CATDESC" not in b_view._tree_model.variable_info("B").all_attributes

    b_view.session.undo()

    assert b_view._tree_model.variable_info("B").catdesc == "field"


def test_adding_a_global_attribute(b_view, monkeypatch):
    monkeypatch.setattr(b_view, "_ask_attribute",
                        lambda *args: ("Mission", [pycdfpp.DataType.CDF_CHAR] * 2, ["MMS", "Cluster"]))

    b_view._inspector.add_attribute.emit("")

    assert [e.value for e in b_view.session.document.attributes["Mission"].entries] == ["MMS", "Cluster"]


def test_renaming_onto_an_existing_attribute_is_refused(b_view, monkeypatch):
    monkeypatch.setattr(b_view, "_ask_attribute", lambda *args: ("CATDESC", [pycdfpp.DataType.CDF_CHAR], ["x"]))

    b_view._inspector.edit_attribute.emit("B", "UNITS")

    assert not b_view.session.is_modified
    assert "CATDESC already exists" in b_view._preview_message.text()


def test_cancelled_dialog_changes_nothing(b_view, monkeypatch):
    monkeypatch.setattr(b_view, "_ask_attribute", lambda *args: None)
    b_view._inspector.edit_attribute.emit("B", "UNITS")
    assert not b_view.session.is_modified


def test_renaming_a_variable_asks_about_references(dist_view, monkeypatch):
    asked = []
    monkeypatch.setattr(dist_view, "_ask_new_name", lambda name: "E")
    monkeypatch.setattr(dist_view, "_ask_update_references", lambda name, refs: asked.append(refs) or "yes")

    dist_view._rename_variable("energy")

    assert asked == [[("dist", "DEPEND_3")]]
    assert "E" in dist_view.session.document and "energy" not in dist_view.session.document
    assert dist_view._tree_model.variable_info("dist").all_attributes["DEPEND_3"] == ["E"]


def test_cancelling_the_reference_question_renames_nothing(dist_view, monkeypatch):
    monkeypatch.setattr(dist_view, "_ask_new_name", lambda name: "E")
    monkeypatch.setattr(dist_view, "_ask_update_references", lambda name, refs: "cancel")
    dist_view._rename_variable("energy")
    assert not dist_view.session.is_modified


def test_deleting_a_variable_warns_about_references(dist_view, monkeypatch):
    warned = []
    monkeypatch.setattr(dist_view, "_confirm_delete", lambda name, refs: warned.append(refs) or True)

    dist_view._delete_variable("phi")

    assert warned == [[("dist", "DEPEND_1")]]
    assert "phi" not in dist_view.session.document
    assert dist_view._tree_model.variable_info("phi") is None


def test_renaming_the_selected_variable_keeps_it_selected(b_view, monkeypatch):
    monkeypatch.setattr(b_view, "_ask_new_name", lambda name: "B_gse")
    b_view._rename_variable("B")
    assert b_view._inspector.current_variable == "B_gse"


def test_new_variable_from_the_dialog_is_added_and_selected(b_view, monkeypatch):
    import numpy as np
    monkeypatch.setattr(b_view, "_ask_variable",
                        lambda: ("labels", pycdfpp.DataType.CDF_CHAR, True, np.array([b"x", b"y"])))

    b_view._new_variable()

    assert b_view.session.document["labels"].is_nrv
    assert b_view._inspector.current_variable == "labels"


def test_new_variable_with_a_taken_name_is_explained(b_view, monkeypatch):
    import numpy as np
    monkeypatch.setattr(b_view, "_ask_variable", lambda: ("B", pycdfpp.DataType.CDF_DOUBLE, True, np.ones(2)))
    b_view._new_variable()
    assert "B already exists" in b_view._preview_message.text()


def test_an_edit_relints_the_edited_document(b_view, qtbot, monkeypatch):
    linted = []
    monkeypatch.setattr(b_view, "_start_lint", linted.append)

    b_view._inspector.delete_attribute.emit("B", "CATDESC")
    b_view._inspector.delete_attribute.emit("B", "UNITS")

    qtbot.waitUntil(lambda: bool(linted), timeout=3000)
    qtbot.wait(200)
    assert len(linted) == 1
    attributes = pycdfpp.load(linted[0])["B"].attributes
    assert "CATDESC" not in attributes and "UNITS" not in attributes


def test_a_url_file_is_linted_from_memory_not_downloaded_again(qtbot, monkeypatch):
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    linted = []
    monkeypatch.setattr(CdfFileView, "_start_lint", lambda self, source: linted.append(source))
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3))

    view = CdfFileView(DocumentSession(from_cdf(cdf), source="https://example.org/f.cdf"),
                       source="https://example.org/f.cdf")
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: bool(linted), timeout=5000)
    assert len(linted) == 1 and isinstance(linted[0], bytes)
    view.release()


def test_export_plotted_data_as_csv(dist_view, tmp_path, monkeypatch):
    target = tmp_path / "dist.csv"
    monkeypatch.setattr(dist_view, "_ask_export_path", lambda name, filters: str(target))

    dist_view._export_data("dist")

    lines = target.read_text().splitlines()
    assert lines[0] == "time,10,100,1000,10000" and len(lines) == 4


_CLOSE_DURING_ANALYSIS = """
import gc, os, sys, time
import numpy as np, pycdfpp
from PySide6.QtWidgets import QApplication
app = QApplication([])
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication, QEvent
import cdf_workbench.file_view as fv
from cdf_workbench.workbench import CdfWorkbenchPanel
real_analyze = fv.analyze_quality
fv.analyze_quality = lambda **kw: time.sleep(1.5) or real_analyze(**kw)
cdf = pycdfpp.CDF()
for name in ("A", "B"):
    cdf.add_variable(name, values=np.ones(3))
    cdf[name].add_attribute("VAR_TYPE", "data")
path = os.path.join(sys.argv[2], "f.cdf")
pycdfpp.save(cdf, path)
panel = CdfWorkbenchPanel()
panel.open_file(path)
app.processEvents(); time.sleep(0.2)
panel._close_tab(0)
QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
gc.collect()
deadline = time.time() + 4
while time.time() < deadline:
    app.processEvents(); time.sleep(0.05); gc.collect()
print("survived", flush=True)
os._exit(0)
"""


def test_closing_a_tab_during_quality_analysis_does_not_abort(tmp_path):
    """Destroying a running QThread is a qFatal: SciQLop would abort and lose every unsaved tab."""
    import os, subprocess, sys
    plugin_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    result = subprocess.run([sys.executable, "-c", _CLOSE_DURING_ANALYSIS, plugin_dir, str(tmp_path)],
                            capture_output=True,
                            text=True, timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0 and "survived" in result.stdout, result.stderr[-2000:]


def test_lint_process_runs_to_completion(qtbot, tmp_path):
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3))
    path = str(tmp_path / "f.cdf")
    pycdfpp.save(cdf, path)
    view = CdfFileView(DocumentSession(from_cdf(pycdfpp.load(path)), source=path), source=path)
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: view._lint_finished, timeout=30000)

    assert view._lint_exit_code == 0
    view.release()


def test_the_document_is_serialized_for_lint_off_the_gui_thread(b_view, qtbot, monkeypatch):
    from PySide6.QtCore import QThread
    import cdf_workbench.file_view as file_view
    on_gui_thread = []
    real = file_view._document_bytes
    monkeypatch.setattr(file_view, "_document_bytes",
                        lambda doc: on_gui_thread.append(QThread.currentThread() is qtbot_main) or real(doc))
    qtbot_main = QThread.currentThread()
    linted = []
    monkeypatch.setattr(b_view, "_start_lint", linted.append)

    b_view._lint_document()

    qtbot.waitUntil(lambda: bool(linted), timeout=5000)
    assert on_gui_thread == [False]


def test_a_document_that_cannot_be_serialized_is_just_not_linted(b_view, qtbot, monkeypatch):
    import cdf_workbench.file_view as file_view
    monkeypatch.setattr(file_view, "_document_bytes", lambda doc: (_ for _ in ()).throw(ValueError("CDF_BYTE")))
    linted = []
    monkeypatch.setattr(b_view, "_start_lint", linted.append)

    b_view._lint_document()

    qtbot.wait(300)
    assert linted == []


def test_replace_fill_on_integer_data_with_a_nan_fillval():
    import numpy as np
    from cdf_workbench.file_view import _replace_fill
    assert _replace_fill(np.array([1, 2], dtype=np.int32), float("nan")).tolist() == [1.0, 2.0]


def test_sparkline_masks_a_float32_fillval():
    import numpy as np
    from cdf_workbench.document import from_cdf
    from cdf_workbench.file_view import AnalysisWorker
    from cdf_workbench.tree_model import CdfTreeModel
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.array([1.0, -1e31, 3.0], dtype=np.float32))
    cdf["B"].add_attribute("FILLVAL", [np.float32(-1e31)], pycdfpp.DataType.CDF_FLOAT)
    doc = from_cdf(cdf)
    info = CdfTreeModel(doc).variable_info("B")
    info.fill_value = -1e31
    worker = AnalysisWorker(doc, {"B": info})
    samples = []
    worker.sparkline_ready.connect(lambda name, s: samples.append(s))

    worker.run()

    assert samples == [[1.0, 3.0]]


def test_deleting_the_shown_variable_clears_its_preview(dist_view, monkeypatch):
    monkeypatch.setattr(dist_view, "_confirm_delete", lambda name, refs: True)
    dist_view.select_variable("dist")
    assert dist_view._previewed is not None and not dist_view._axis_bar.isHidden()

    dist_view._delete_variable("dist")

    assert dist_view._previewed is None
    assert dist_view._axis_bar.isHidden() and dist_view._log_y.isHidden()


def test_export_path_gets_the_suffix_of_the_chosen_filter():
    from cdf_workbench.file_view import _with_filter_suffix
    assert _with_filter_suffix("/tmp/dist", "NumPy (*.npz)") == "/tmp/dist.npz"
    assert _with_filter_suffix("/tmp/dist", "CSV (*.csv)") == "/tmp/dist.csv"
    assert _with_filter_suffix("/tmp/dist.csv", "NumPy (*.npz)") == "/tmp/dist.csv"


def test_values_dialog_returns_the_edited_values(qtbot):
    import numpy as np
    from cdf_workbench.document import from_cdf
    from cdf_workbench.values_dialog import ValuesDialog
    cdf = pycdfpp.CDF()
    cdf.add_variable("labels", values=np.array([b"Bx", b"By"]), is_nrv=True)
    var = from_cdf(cdf)["labels"]
    dialog = ValuesDialog("labels", var)
    qtbot.addWidget(dialog)

    dialog._table.item(1, 0).setText("B_y")
    dialog._accept()

    assert list(dialog.result_values().ravel()) == [b"Bx", b"B_y"]


def test_values_dialog_explains_a_bad_cell_and_stays_open(qtbot):
    import numpy as np
    from cdf_workbench.document import from_cdf
    from cdf_workbench.values_dialog import ValuesDialog
    cdf = pycdfpp.CDF()
    cdf.add_variable("E", values=np.array([1.0, 2.0]), is_nrv=True)
    dialog = ValuesDialog("E", from_cdf(cdf)["E"])
    qtbot.addWidget(dialog)

    dialog._table.item(0, 0).setText("x")
    dialog._accept()

    assert dialog.result_values() is None and "row 1, column 1" in dialog._error.text()


def test_edit_values_from_the_tree(b_view, monkeypatch):
    import numpy as np
    monkeypatch.setattr(b_view, "_ask_values", lambda name, var: np.array([7.0, 8.0, 9.0]))

    b_view._edit_values("B")

    assert list(b_view.session.document["B"].values) == [7.0, 8.0, 9.0]
    assert b_view.session.is_modified


def test_preview_labels_of_a_non_utf8_label_variable():
    import numpy as np
    from cdf_workbench.file_view import _text_labels
    assert _text_labels(np.array([b"caf\xe9", b"ok"])) == ["caf\udce9", "ok"]


def test_a_failing_values_dialog_is_reported(b_view, monkeypatch):
    def boom(name, var):
        raise UnicodeDecodeError("utf-8", b"\xe9", 0, 1, "invalid")
    monkeypatch.setattr(b_view, "_ask_values", boom)

    b_view._edit_values("B")

    assert "Can't edit B" in b_view._preview_message.text()


def test_garbage_lint_output_is_not_a_report():
    from cdf_workbench.file_view import _parse_lint_output
    from cdf_workbench.lint import LintIssue, LintReport, report_to_json
    assert _parse_lint_output(b"Warning: something printed\n[]") is None
    assert _parse_lint_output(b"\xff\xfe") is None
    report = LintReport([LintIssue("ERROR", "m", "r", "B")])
    assert _parse_lint_output(report_to_json(report).encode()) == report


def test_finished_lint_processes_are_deleted(qtbot, tmp_path):
    import numpy as np
    from PySide6.QtCore import QCoreApplication, QEvent, QProcess
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3))
    path = str(tmp_path / "f.cdf")
    pycdfpp.save(cdf, path)
    view = CdfFileView(DocumentSession(from_cdf(pycdfpp.load(path)), source=path), source=path)
    qtbot.addWidget(view)
    for _ in range(2):
        view._start_lint(path)
        qtbot.waitUntil(lambda: view._lint_finished, timeout=30000)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    assert view.findChildren(QProcess) == []
    view.release()


def test_a_late_lint_input_from_an_older_edit_is_dropped(b_view, qtbot, monkeypatch):
    import threading
    import cdf_workbench.file_view as file_view
    first_may_finish = threading.Event()
    real = file_view._document_bytes
    calls = []

    def serialize(doc):
        calls.append(doc)
        if len(calls) == 1:
            first_may_finish.wait(10)
        return real(doc)
    monkeypatch.setattr(file_view, "_document_bytes", serialize)
    linted = []
    monkeypatch.setattr(b_view, "_start_lint", linted.append)

    b_view._lint_document()
    qtbot.waitUntil(lambda: len(calls) == 1)
    b_view._inspector.delete_attribute.emit("B", "CATDESC")
    b_view._lint_document()
    qtbot.waitUntil(lambda: len(linted) == 1, timeout=5000)
    first_may_finish.set()
    qtbot.wait(300)

    assert len(linted) == 1
    assert "CATDESC" not in pycdfpp.load(linted[0])["B"].attributes


def test_quality_follows_value_edits(b_view, qtbot):
    import numpy as np
    from cdf_workbench.document import Attribute
    from cdf_workbench.edits import set_variable_attribute, set_variable_values
    qtbot.waitUntil(lambda: "B" in b_view._quality_reports, timeout=5000)
    assert b_view._quality_reports["B"].fill_percentage == 0.0

    b_view.session.apply(lambda d: set_variable_values(
        set_variable_attribute(d, "B", None, "FILLVAL", Attribute([-1e31], pycdfpp.DataType.CDF_DOUBLE)),
        "B", np.array([1.0, -1e31, 3.0])))

    qtbot.waitUntil(lambda: b_view._quality_reports["B"].fill_percentage > 0, timeout=5000)


def test_editing_a_mixed_type_global_attribute_keeps_each_entry_type(qtbot):
    import numpy as np
    from cdf_workbench.attribute_dialog import AttributeDialog
    T = pycdfpp.DataType
    dialog = AttributeDialog("Edit Mixed", "Mixed", T.CDF_INT4, ["0, 1", "1.5"], multi_entry=True,
                             entry_types=[T.CDF_INT4, T.CDF_DOUBLE])
    qtbot.addWidget(dialog)
    assert dialog._type.currentData() is None

    dialog._value.setPlainText("3, 4\n2.5")
    dialog._accept()

    assert dialog.result_attribute() == ("Mixed", [T.CDF_INT4, T.CDF_DOUBLE], [[3, 4], [2.5]])


def test_an_unmodified_local_document_is_linted_from_disk(qtbot, tmp_path, monkeypatch):
    """No serialization at all, whatever the size: also after undoing back to the saved state."""
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3))
    cdf["B"].add_attribute("UNITS", "nT")
    path = str(tmp_path / "f.cdf")
    pycdfpp.save(cdf, path)
    linted = []
    monkeypatch.setattr(CdfFileView, "_start_lint", lambda self, source: linted.append(source))
    view = CdfFileView(DocumentSession(from_cdf(pycdfpp.load(path)), source=path), source=path)
    qtbot.addWidget(view)
    view._inspector.delete_attribute.emit("B", "UNITS")
    view.session.undo()

    linted.clear()
    view._lint_document()
    qtbot.wait(300)

    assert linted == [path]
    view.release()


def test_a_modified_document_too_big_for_memory_is_not_serialized(b_view, monkeypatch):
    import cdf_workbench.file_view as file_view
    monkeypatch.setattr(file_view, "available_memory", lambda: 10)
    assert file_view._document_bytes(b_view.session.document) is None
    monkeypatch.setattr(file_view, "available_memory", lambda: 10**12)
    assert file_view._document_bytes(b_view.session.document) is not None


def test_real_lint_reports_issues_and_follows_edits(qtbot, tmp_path):
    """Runs AstraLint for real, from disk on open and from memory after an edit."""
    pytest.importorskip("astralint")
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    epochs = np.datetime64("2020-01-01", "ns") + np.arange(3).astype("timedelta64[s]")
    cdf.add_variable("Epoch", values=epochs, data_type=pycdfpp.DataType.CDF_TIME_TT2000)
    cdf.add_variable("B", values=np.ones(3))
    cdf["B"].add_attribute("VAR_TYPE", "data")
    cdf["B"].add_attribute("DEPEND_0", "Epoch")
    path = str(tmp_path / "f.cdf")
    pycdfpp.save(cdf, path)
    view = CdfFileView(DocumentSession(from_cdf(pycdfpp.load(path)), source=path), source=path)
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: view._lint_report is not None, timeout=60000)
    before = view._lint_report
    assert before.issues_for_variable("B")

    from cdf_workbench.document import Attribute
    from cdf_workbench.edits import set_variable_attribute
    view.session.apply(lambda d: set_variable_attribute(d, "B", None, "UNITS",
                                                        Attribute("nT", pycdfpp.DataType.CDF_CHAR)))
    view._refresh_derived()
    qtbot.waitUntil(lambda: view._lint_report is not before, timeout=60000)
    view.release()


def _view_of(qtbot, cdf):
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)
    return view


def _cdf_with_epoch(time_type=pycdfpp.DataType.CDF_EPOCH):
    import numpy as np
    cdf = pycdfpp.CDF()
    seconds = np.array([0, 4, 8, 20], dtype="timedelta64[s]")
    cdf.add_variable("Epoch", values=np.datetime64("2020-01-01", "ns") + seconds, data_type=time_type)
    cdf.add_variable("B", values=np.arange(4.0))
    cdf["B"].add_attribute("DEPEND_0", "Epoch")
    cdf["B"].add_attribute("VAR_TYPE", "data")
    return cdf


@pytest.mark.parametrize("time_type", [pycdfpp.DataType.CDF_TIME_TT2000, pycdfpp.DataType.CDF_EPOCH,
                                       pycdfpp.DataType.CDF_EPOCH16])
def test_a_time_variable_is_plotted_as_the_step_between_its_records(qtbot, time_type):
    import numpy as np
    view = _view_of(qtbot, _cdf_with_epoch(time_type))

    bundle = view._read_bundle(view._tree_model.variable_info("Epoch"))

    assert bundle.is_time_axis and bundle.x[0] == np.datetime64("2020-01-01", "s").astype(float)
    np.testing.assert_allclose(bundle.values, [np.nan, 4.0, 4.0, 12.0])
    assert bundle.hints.component_labels == ["time step"]
    view.release()


def test_following_a_link_shows_a_variable_the_filter_hides(qtbot):
    view = _view_of(qtbot, _cdf_with_epoch())
    view._search.setText("B")

    view.select_variable("Epoch")

    assert view._inspector.current_variable == "Epoch"
    assert view._search.text() == ""
    view.release()


def test_a_filter_that_shows_the_target_stays(qtbot):
    view = _view_of(qtbot, _cdf_with_epoch())
    view._search.setText("epo")

    view.select_variable("Epoch")

    assert view._search.text() == "epo"
    view.release()


def test_the_quality_line_follows_an_analysis_that_ends_after_the_selection(qtbot):
    from cdf_workbench.quality import QualityReport
    view = _view_of(qtbot, _cdf_with_epoch())
    view.select_variable("B")

    view._on_quality_result("B", QualityReport(25.0, 0.0, 0, 4))

    assert "75% valid" in view._inspector._quality_line.text()
    view._on_quality_result("other", QualityReport(100.0, 0.0, 0, 4))
    assert "75% valid" in view._inspector._quality_line.text()
    view.release()


def test_the_size_given_to_the_preview_survives_a_change_of_tab(qtbot):
    view = _view_of(qtbot, _cdf_with_epoch())
    view.select_variable("B")
    view.resize(900, 700)
    view.show()
    top, bottom = view._right_splitter.sizes()
    assert abs(top - bottom) < 0.2 * (top + bottom)

    view._right_splitter.setSizes([200, 500])
    chosen = view._right_splitter.sizes()
    view.hide()
    view.show()

    assert view._right_splitter.sizes() == chosen
    view.release()


def test_a_name_that_python_refuses_is_sent_to_the_console_under_a_usable_one(qtbot):
    import numpy as np
    sent = {}
    cdf = _cdf_with_epoch()
    cdf.add_variable("1st flux (H+)", values=np.arange(4.0))
    view = _view_of(qtbot, cdf)
    view._main_window = type("Window", (), {"push_variables_to_console": staticmethod(sent.update)})()

    view._send_to_console("1st flux (H+)")
    view._send_to_console("Epoch")

    assert list(sent) == ["_1st_flux__H__", "Epoch"]
    assert sent["Epoch"].dtype.kind == "M"
    assert "Epoch" in view._preview_message.text()
    view.release()


def _cdf_with_labels():
    import numpy as np
    cdf = _cdf_with_epoch()
    cdf.add_variable("labels", values=np.array([[b"Bx", b"By"]]), is_nrv=True)
    cdf.add_variable("wide", values=np.ones((4, 100)))
    return cdf


def _shown_tab(view):
    return view._pages.tabText(view._pages.currentIndex())


def test_a_variable_that_cannot_be_plotted_shows_its_values_and_why(qtbot):
    view = _view_of(qtbot, _cdf_with_labels())

    view.select_variable("labels")
    assert _shown_tab(view) == "Values"
    assert view._values.view.model().rowCount() == 2
    assert view._preview_message.text() == "Not plotted: it is text"

    view.select_variable("wide")
    assert "100 lines" in view._preview_message.text()

    view.select_variable("B")
    assert _shown_tab(view) == "Preview" and view._preview_message.isHidden()
    view.release()


def test_someone_reading_values_keeps_reading_values(qtbot):
    view = _view_of(qtbot, _cdf_with_labels())
    view.select_variable("B")
    view._pages.tabBarClicked.emit(1)
    view._pages.setCurrentIndex(1)

    view.select_variable("Epoch")

    assert _shown_tab(view) == "Values"
    assert view._values.view.model().data(view._values.view.model().index(1, 0)).startswith("2020-01-01T00:00:04")
    view.release()


def test_values_have_the_times_and_the_names_of_the_variable(qtbot):
    from PySide6.QtCore import Qt
    view = _view_of(qtbot, _cdf_with_epoch())
    view.select_variable("B")
    view._pages.setCurrentIndex(1)
    model = view._values.view.model()

    assert model.headerData(1, Qt.Vertical).startswith("2020-01-01T00:00:04")
    assert model.data(model.index(1, 0)) == "1.0"
    view.release()


def test_plotting_what_cannot_be_plotted_says_why(qtbot):
    view = _view_of(qtbot, _cdf_with_labels())
    view._main_window = object()
    view.select_variable("labels")
    view._preview_message.hide()

    view._plot_new_panel("labels")

    assert "it is text" in view._preview_message.text() and not view._preview_message.isHidden()
    view.release()


def test_the_filter_also_reads_descriptions_and_says_when_nothing_matches(qtbot):
    cdf = _cdf_with_epoch()
    cdf["B"].add_attribute("CATDESC", "Magnetic field")
    view = _view_of(qtbot, cdf)

    view._search.setText("magnetic")
    shown = view._proxy_model
    assert shown.data(shown.index(0, 0, shown.index(0, 0))) == "B"
    assert view._no_match.isHidden()

    view._search.setText("nothing like this")
    assert not view._no_match.isHidden()
    view.release()


def test_the_inspector_links_what_exists_and_lists_the_users_of_a_variable(qtbot):
    view = _view_of(qtbot, _cdf_with_epoch())

    view.select_variable("B")
    assert view._inspector.links == {"DEPEND_0": "Epoch"}
    view.select_variable("Epoch")
    assert view._inspector.used_by == ["B"]
    view.release()


def test_the_list_of_variables_starts_wide_enough_for_their_names(qtbot):
    view = _view_of(qtbot, _cdf_with_epoch())
    view.resize(1400, 800)
    view.show()

    left, right = view._splitter.sizes()

    assert 380 <= left <= 520
    view.release()


@pytest.mark.parametrize("time_type", [pycdfpp.DataType.CDF_TIME_TT2000, pycdfpp.DataType.CDF_EPOCH])
def test_times_stored_as_a_table_of_one_column_are_times(qtbot, time_type):
    """a1_k0_mpa: Epoch is (991, 1)."""
    import numpy as np
    from PySide6.QtCore import Qt
    times = np.datetime64("2020-01-01", "ns") + np.array([[0], [4], [8]], dtype="timedelta64[s]")
    cdf = pycdfpp.CDF()
    cdf.add_variable("Epoch", values=times, data_type=time_type)
    cdf.add_variable("T", values=np.ones((3, 2)))
    cdf["T"].add_attribute("DEPEND_0", "Epoch")
    view = _view_of(qtbot, cdf)

    assert view._read_bundle(view._tree_model.variable_info("T")).x.shape == (3,)
    step = view._read_bundle(view._tree_model.variable_info("Epoch"))
    assert step.x.shape == step.values.shape == (3,)
    view.select_variable("T")
    view._pages.setCurrentIndex(1)
    assert view._values.view.model().headerData(1, Qt.Vertical) == "2020-01-01T00:00:04.000000000"
    view.release()


def test_a_variable_using_another_twice_is_listed_once(qtbot):
    cdf = _cdf_with_epoch()
    cdf.add_variable("B_err", values=[0.1] * 4)
    for name in ("DELTA_PLUS_VAR", "DELTA_MINUS_VAR"):
        cdf["B"].add_attribute(name, "B_err")
    view = _view_of(qtbot, cdf)

    view.select_variable("B_err")

    assert view._inspector.used_by == ["B"]
    view.release()


@pytest.fixture
def everything_is_big(monkeypatch):
    from cdf_workbench import file_view
    monkeypatch.setattr(file_view, "READ_AT_ONCE_BYTES", 0)


def _threads_reading(view, monkeypatch):
    import threading
    readers, read = [], view._read_raw_values
    monkeypatch.setattr(view, "_read_raw_values", lambda name: readers.append((name, threading.get_ident())) or read(name))
    return readers


def test_a_big_variable_is_read_without_freezing_the_window(dist_view, everything_is_big, qtbot, monkeypatch):
    import threading
    readers = _threads_reading(dist_view, monkeypatch)

    dist_view.select_variable("dist")
    assert "Reading" in dist_view._preview_message.text() and dist_view._preview._active_key is None

    qtbot.waitUntil(lambda: dist_view._preview._active_key == (True, True), timeout=3000)
    assert dist_view._preview_message.isHidden()
    assert readers and threading.get_ident() not in {thread for _, thread in readers}


def test_only_the_variable_selected_last_is_shown(dist_view, everything_is_big, qtbot):
    dist_view.select_variable("dist")
    dist_view.select_variable("Epoch")

    qtbot.waitUntil(lambda: dist_view._preview._active_key is not None, timeout=3000)
    qtbot.wait(100)

    assert dist_view._preview._active_key == (False, True)


def test_big_tables_are_read_in_the_background_too(dist_view, everything_is_big, qtbot, monkeypatch):
    import threading
    readers = _threads_reading(dist_view, monkeypatch)
    dist_view._reads_values = True

    dist_view.select_variable("dist")

    qtbot.waitUntil(lambda: dist_view._values.view.model() is not None
                    and dist_view._values.view.model().columnCount() == 24, timeout=3000)
    assert [name for name, _ in readers] == ["dist"], "the hidden preview must not be computed"
    assert readers[0][1] != threading.get_ident()


def test_a_background_problem_is_told(dist_view, everything_is_big, qtbot, monkeypatch):
    def fail(name):
        raise OSError("disk gone")
    monkeypatch.setattr(dist_view, "_read_raw_values", fail)

    dist_view.select_variable("dist")

    qtbot.waitUntil(lambda: "disk gone" in dist_view._preview_message.text(), timeout=3000)


def test_plotting_what_the_preview_shows_reads_nothing_again(dist_view, monkeypatch):
    dist_view.select_variable("dist")
    readers = _threads_reading(dist_view, monkeypatch)
    info = dist_view._tree_model.variable_info("dist")

    shown = dist_view._read_bundle(info)
    assert readers == []

    dist_view._modes["dist"] = (0, "sum", "plot")
    assert dist_view._read_bundle(info) is not shown and len(readers) == 1


def test_an_axis_of_another_size_does_not_prevent_plotting(qtbot):
    """po_vis: images of 256 x 256 whose DEPEND_1 has 18 values."""
    import numpy as np
    cdf = _cdf_with_epoch()
    cdf.add_variable("columns", values=np.arange(3.0), is_nrv=True)
    cdf.add_variable("image", values=np.ones((4, 6)))
    for name, value in (("DEPEND_0", "Epoch"), ("DEPEND_1", "columns"), ("DISPLAY_TYPE", "spectrogram")):
        cdf["image"].add_attribute(name, value)
    view = _view_of(qtbot, cdf)

    assert view._read_bundle(view._tree_model.variable_info("image")).depend_1 is None
    view.release()


def test_lines_sent_to_a_panel_keep_the_names_of_the_components():
    import numpy as np
    from SciQLop.core.plot_hints import PlotHints
    from cdf_workbench.file_view import PlotBundle, _send_line
    calls = []
    panel = type("Panel", (), {"plot_data": lambda self, *args, **options: calls.append(options) or (None, None)})()

    for labels in (["Bx", "By"], ["B"]):
        _send_line(panel, PlotBundle(np.arange(3.0), np.ones((3, 2)), None, PlotHints(component_labels=labels), True))

    assert calls == [{"labels": ["Bx", "By"]}, {}]


def test_editing_the_times_moves_the_variable_that_uses_them(qtbot):
    import numpy as np
    from cdf_workbench.edits import set_variable_values
    view = _view_of(qtbot, _cdf_with_epoch(pycdfpp.DataType.CDF_TIME_TT2000))
    before = view._read_bundle(view._tree_model.variable_info("B")).x
    later = np.datetime64("2021-01-01", "ns") + np.arange(4).astype("timedelta64[s]")

    view.session.apply(lambda d: set_variable_values(d, "Epoch", later))

    assert view._read_bundle(view._tree_model.variable_info("B")).x[0] > before[0]
    view.release()


def test_times_that_do_not_fit_in_memory_are_refused_too(qtbot, monkeypatch):
    from cdf_workbench import file_view
    view = _view_of(qtbot, _cdf_with_epoch())
    monkeypatch.setattr(file_view, "available_memory", lambda: 40)

    with pytest.raises(MemoryError):
        file_view._record_axis(view.session.document["Epoch"])
    view.release()


def test_names_and_messages_from_a_file_are_plain_text(b_view):
    from PySide6.QtCore import Qt
    labels = [b_view._preview_message, b_view._inspector._header]
    labels += [b_view._inspector._attrs_grid.itemAtPosition(r, 0).widget() for r in range(5)]

    assert {label.textFormat() for label in labels} == {Qt.PlainText}


_MANY_LINTS = """
import faulthandler, gc, os, sys, time
faulthandler.enable()
from PySide6.QtWidgets import QApplication
app = QApplication([])
sys.path.insert(0, sys.argv[1])
import numpy as np, pycdfpp
import cdf_workbench.file_view as fv
from cdf_workbench.document import DocumentSession, from_cdf
cdf = pycdfpp.CDF()
cdf.add_variable("B", values=np.ones(3))
fv.sys = type("sys", (), {"executable": "/bin/true"})
end = time.time() + 8
while time.time() < end:
    views = [fv.CdfFileView(DocumentSession(from_cdf(cdf))) for _ in range(4)]
    for _ in range(15):
        for view in views + views[:1]:
            view._start_lint("f.cdf")
        while any(view._lint_process for view in views):
            app.processEvents(); gc.collect(0)
    views[0].release()
print("survived", flush=True)
os._exit(0)
"""


def test_the_end_of_a_lint_process_does_not_crash(tmp_path):
    """The process was both deleted by Qt and kept by its own callback: a bus error, once in a while."""
    import os, subprocess, sys
    plugin_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    result = subprocess.run([sys.executable, "-c", _MANY_LINTS, plugin_dir], capture_output=True, text=True,
                            timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0 and "survived" in result.stdout, result.stderr[:2000]


def test_a_time_going_backwards_is_told(qtbot):
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    seconds = np.array([0, 1, 2, 3, 2, 4, 5])
    cdf.add_variable("Epoch", np.datetime64("2020-01-01", "ns") + seconds * np.timedelta64(1, "s"),
                     pycdfpp.DataType.CDF_TIME_TT2000, attributes={"VAR_TYPE": "support_data"})
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)
    view.select_variable("Epoch")
    qtbot.waitUntil(lambda: "1 backwards" in view._inspector._quality_line.text())
    assert view._delegate.badge("Epoch") == ("time", "error")
    view._pages.setCurrentWidget(view._values)
    assert "1 backwards" in view._values.summary.text()


def test_a_filter_hiding_the_selected_variable_reads_no_other(qtbot, monkeypatch):
    import numpy as np
    from cdf_workbench.document import DocumentSession, from_cdf
    from cdf_workbench.file_view import CdfFileView
    cdf = pycdfpp.CDF()
    for name in ("alpha", "beta", "gamma"):
        cdf.add_variable(name, np.arange(5.0), attributes={"VAR_TYPE": "data"})
    view = CdfFileView(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(view)
    view.select_variable("beta")
    read = []
    monkeypatch.setattr(view, "_show_page", lambda *a: read.append(view._inspector.current_variable))

    view._search.setText("gam")
    assert view._inspector.current_variable == "beta" and read == []
    view._search.setText("a")
    assert view._tree_view.currentIndex().data() == "beta" and read == []
    view._search.setText("gam")
    view._tree_view.setCurrentIndex(view._proxy_model.index(0, 0, view._proxy_model.index(0, 0)))
    assert read == ["gamma"]
