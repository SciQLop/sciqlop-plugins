"""Tests for the CdfWorkbenchPanel tab lifecycle."""
import gc
from pathlib import Path
import pytest
import numpy as np
import pycdfpp

pytest.importorskip("SciQLopPlots")

from PySide6.QtWidgets import QApplication


def force_gc():
    gc.collect()
    QApplication.processEvents()
    gc.collect()


@pytest.fixture
def cdf_file(tmp_path):
    path = tmp_path / "sample.cdf"
    cdf = pycdfpp.CDF()
    epochs = np.arange(
        np.datetime64("2020-01-01"),
        np.datetime64("2020-01-01T00:00:10"),
        np.timedelta64(1, "s"),
    ).astype("datetime64[ns]")
    cdf.add_variable("Epoch", values=epochs, is_nrv=False)
    cdf.add_variable(
        "Bt",
        values=np.random.rand(10).astype(np.float32),
        is_nrv=False,
    )
    cdf["Bt"].add_attribute("VAR_TYPE", "data")
    cdf["Bt"].add_attribute("DEPEND_0", "Epoch")
    cdf["Bt"].add_attribute("UNITS", "nT")
    cdf["Bt"].add_attribute("FILLVAL", [np.float32(-1e31)])
    cdf["Bt"].add_attribute("VALIDMIN", [np.float32(0.0)])
    cdf["Bt"].add_attribute("VALIDMAX", [np.float32(100.0)])
    cdf["Epoch"].add_attribute("VAR_TYPE", "support_data")
    pycdfpp.save(cdf, str(path))
    return str(path)


@pytest.fixture
def panel(qtbot):
    from cdf_workbench.workbench import CdfWorkbenchPanel
    w = CdfWorkbenchPanel()
    qtbot.addWidget(w)
    w.show()
    return w


def test_open_and_close_tab(panel, cdf_file, qtbot):
    """Opening a file then closing its tab must not crash."""
    panel.open_file(cdf_file)
    qtbot.wait(50)
    assert panel._tabs.count() == 2  # file tab + "+"
    panel._close_tab(0)
    qtbot.wait(50)
    force_gc()
    assert panel._tabs.count() == 1


def test_open_tab_has_no_close_button(panel, cdf_file, qtbot):
    """The "+" tab cannot be closed, so it must not show a dead close cross."""
    from PySide6.QtWidgets import QTabBar
    panel.open_file(cdf_file)
    qtbot.wait(50)
    bar = panel._tabs.tabBar()
    plus = bar.count() - 1
    assert bar.tabText(plus) == "+"
    assert bar.tabButton(plus, QTabBar.LeftSide) is None
    assert bar.tabButton(plus, QTabBar.RightSide) is None
    assert bar.tabButton(0, QTabBar.RightSide) or bar.tabButton(0, QTabBar.LeftSide)


def test_open_close_multiple_tabs(panel, cdf_file, qtbot, tmp_path):
    """Opening and closing multiple tabs in sequence must not crash."""
    for i in range(3):
        copy = str(tmp_path / f"copy{i}.cdf")
        pycdfpp.save(pycdfpp.load(cdf_file), copy)
        panel.open_file(copy)
        qtbot.wait(20)
    assert panel._tabs.count() == 4
    while panel._tabs.count() > 1:
        panel._close_tab(0)
        qtbot.wait(20)
        force_gc()
    assert panel._tabs.count() == 1


def test_modified_tab_title_gets_a_dot(panel, cdf_file, qtbot):
    from dataclasses import replace
    panel.open_file(cdf_file)
    session = panel._tabs.widget(0).session
    assert panel._tabs.tabText(0) == "sample.cdf"

    session.apply(lambda d: replace(d, attributes={}))
    assert panel._tabs.tabText(0) == "sample.cdf •"

    session.mark_saved()
    assert panel._tabs.tabText(0) == "sample.cdf"


def test_url_loads_in_the_background_and_opens_on_a_variable(panel, cdf_file, qtbot, monkeypatch):
    import cdf_workbench.workbench as workbench
    from cdf_workbench.loader import load_cdf
    monkeypatch.setattr(workbench, "load_cdf", lambda source, **kw: load_cdf(cdf_file))

    panel.open_file("https://example.org/data/sample.cdf", variable="Bt")

    qtbot.waitUntil(lambda: panel._tabs.count() == 2)
    view = panel._tabs.widget(0)
    assert panel._tabs.tabText(0) == "sample.cdf"
    assert view._previewed is not None and view._previewed.name == "Bt"


def test_a_failed_load_is_shown_on_the_open_page(panel, qtbot):
    panel.open_file("/nonexistent/file.cdf")

    assert panel._tabs.count() == 1
    assert "File not found" in panel._open_page.status()


def _modify(view):
    from dataclasses import replace
    from cdf_workbench.document import Attribute, GlobalAttribute
    edited = GlobalAttribute((Attribute("yes", pycdfpp.DataType.CDF_CHAR),))
    view.session.apply(lambda d: replace(d, attributes={**d.attributes, "Edited": edited}))


def _was_saved(path):
    return "Edited" in pycdfpp.load(path).attributes


def test_save_writes_the_file_and_clears_the_dot(panel, cdf_file, qtbot):
    panel.open_file(cdf_file)
    _modify(panel._tabs.widget(0))

    panel.save_tab(0)

    assert panel._tabs.tabText(0) == "sample.cdf"
    assert _was_saved(cdf_file)


def test_save_as_renames_the_tab(panel, cdf_file, qtbot, tmp_path, monkeypatch):
    target = str(tmp_path / "copy.cdf")
    monkeypatch.setattr(panel, "_ask_save_path", lambda name: target)
    panel.open_file(cdf_file)

    panel.save_tab_as(0)

    assert panel._tabs.tabText(0) == "copy.cdf"
    assert pycdfpp.load(target) is not None


@pytest.mark.parametrize("answer, closed, saved", [("cancel", False, False), ("discard", True, False),
                                                    ("save", True, True)])
def test_closing_a_modified_tab_asks_first(panel, cdf_file, qtbot, monkeypatch, answer, closed, saved):
    monkeypatch.setattr(panel, "_ask_unsaved", lambda name: answer)
    panel.open_file(cdf_file)
    _modify(panel._tabs.widget(0))

    panel._close_tab(0)

    assert (panel._tabs.count() == 1) == closed
    assert _was_saved(cdf_file) == saved


def test_saving_a_url_file_asks_where(panel, cdf_file, qtbot, tmp_path, monkeypatch):
    import cdf_workbench.workbench as workbench
    from cdf_workbench.loader import load_cdf
    monkeypatch.setattr(workbench, "load_cdf", lambda source, **kw: load_cdf(cdf_file))
    asked = []
    monkeypatch.setattr(panel, "_ask_save_path", lambda name: asked.append(name) or "")
    panel.open_file("https://example.org/sample.cdf")
    qtbot.waitUntil(lambda: panel._tabs.count() == 2)

    panel.save_tab(0)

    assert asked == ["sample.cdf"]


def test_undo_shortcut_reverts_the_current_tab(panel, cdf_file, qtbot):
    panel.open_file(cdf_file)
    view = panel._tabs.widget(0)
    _modify(view)

    panel.undo_current()

    assert panel._tabs.tabText(0) == "sample.cdf"
    panel.redo_current()
    assert panel._tabs.tabText(0) == "sample.cdf •"


def test_console_add_variable_acts_on_the_current_tab(panel, cdf_file, qtbot):
    """In SciQLop's console: plugins.cdf_workbench.add_variable(...)."""
    with pytest.raises(ValueError, match="Open a CDF"):
        panel.add_variable("x", [1.0])
    panel.open_file(cdf_file)

    panel.add_variable("Bmag", np.ones(10), {"UNITS": "nT", "DEPEND_0": "Epoch"})

    doc = panel._tabs.widget(0).session.document
    assert doc["Bmag"].attributes["DEPEND_0"].value == "Epoch"
    assert panel._tabs.tabText(0) == "sample.cdf •"


def test_export_structure_as_yaml(panel, cdf_file, qtbot, tmp_path, monkeypatch):
    import yaml
    target = tmp_path / "s.yaml"
    monkeypatch.setattr(panel, "_ask_export_path", lambda name, filters: str(target))
    panel.open_file(cdf_file)

    panel.export_structure(0)

    assert set(yaml.safe_load(target.read_text())["variables"]) == {"Epoch", "Bt"}


def test_save_subset_keeps_what_the_variables_need(panel, cdf_file, qtbot, tmp_path, monkeypatch):
    target = str(tmp_path / "sub.cdf")
    monkeypatch.setattr(panel, "_ask_variables", lambda names: ["Bt"])
    monkeypatch.setattr(panel, "_ask_save_path", lambda name: target)
    panel.open_file(cdf_file)

    panel.save_subset(0)

    assert list(pycdfpp.load(target).keys()) == ["Epoch", "Bt"]
    assert panel._tabs.tabText(0) == "sample.cdf"


def test_opening_an_open_file_switches_to_its_tab(panel, cdf_file, qtbot, tmp_path):
    import os
    link = tmp_path / "link.cdf"
    os.symlink(cdf_file, link)
    panel.open_file(cdf_file)
    panel._tabs.setCurrentIndex(1)

    panel.open_file(str(link))

    assert panel._tabs.count() == 2 and panel._tabs.currentIndex() == 0


def test_save_as_onto_a_file_open_in_another_tab_is_refused(panel, cdf_file, qtbot, tmp_path, monkeypatch):
    other = str(tmp_path / "other.cdf")
    pycdfpp.save(pycdfpp.load(cdf_file), other)
    panel.open_file(cdf_file)
    panel.open_file(other)
    monkeypatch.setattr(panel, "_ask_save_path", lambda name: other)

    assert not panel.save_tab_as(0)

    assert "already open" in panel._tabs.widget(0)._preview_message.text()
    assert panel._tabs.widget(0).session.source == cdf_file


def test_a_url_is_downloaded_once_and_status_lists_every_download(panel, cdf_file, qtbot, monkeypatch):
    import threading
    import cdf_workbench.workbench as workbench
    from cdf_workbench.loader import load_cdf
    release = {u: threading.Event() for u in ("https://h/a.cdf", "https://h/b.cdf")}
    calls = []

    def slow_load(source, **kw):
        calls.append(source)
        release[source].wait(10)
        return load_cdf(cdf_file)
    monkeypatch.setattr(workbench, "load_cdf", slow_load)

    panel.open_file("https://h/a.cdf")
    panel.open_file("https://h/a.cdf")
    panel.open_file("https://h/b.cdf")
    qtbot.waitUntil(lambda: len(calls) == 2)
    assert "a.cdf" in panel._open_page.status() and "b.cdf" in panel._open_page.status()

    release["https://h/a.cdf"].set()
    qtbot.waitUntil(lambda: panel._tabs.count() == 2)
    assert "b.cdf" in panel._open_page.status() and "a.cdf" not in panel._open_page.status()
    release["https://h/b.cdf"].set()
    qtbot.waitUntil(lambda: panel._tabs.count() == 3)
    assert sorted(calls) == ["https://h/a.cdf", "https://h/b.cdf"]
    assert panel._open_page.status() == ""


def test_compare_with_another_open_tab(panel, cdf_file, qtbot, tmp_path):
    from cdf_workbench.compare_view import CompareView
    other = str(tmp_path / "other.cdf")
    cdf = pycdfpp.load(cdf_file)
    cdf["Bt"].attributes["UNITS"].set_value("pT")
    pycdfpp.save(cdf, other)
    panel.open_file(cdf_file)
    panel.open_file(other)

    panel.compare_tabs(0, 1)

    view = panel._tabs.currentWidget()
    assert isinstance(view, CompareView)
    assert panel._tabs.tabText(panel._tabs.currentIndex()) == "sample ↔ other"
    units = next(c for r in view.rows() if r.name == "Bt" for c in r.children if c.name == "UNITS")
    assert (units.old, units.new) == ("nT", "pT")


def test_closing_a_tab_closes_its_comparisons(panel, cdf_file, qtbot, tmp_path):
    from cdf_workbench.compare_view import CompareView
    other = str(tmp_path / "other.cdf")
    pycdfpp.save(pycdfpp.load(cdf_file), other)
    panel.open_file(cdf_file)
    panel.open_file(other)
    panel.compare_tabs(0, 1)
    assert any(isinstance(panel._tabs.widget(i), CompareView) for i in range(panel._tabs.count()))

    panel._close_tab(0)

    assert not any(isinstance(panel._tabs.widget(i), CompareView) for i in range(panel._tabs.count()))
    assert [panel._tabs.tabText(i) for i in range(panel._tabs.count())] == ["other.cdf", "+"]


def test_a_second_request_while_downloading_keeps_its_variable(panel, cdf_file, qtbot, monkeypatch):
    import threading
    import cdf_workbench.workbench as workbench
    from cdf_workbench.loader import load_cdf
    release = threading.Event()
    monkeypatch.setattr(workbench, "load_cdf", lambda source, **kw: release.wait(10) and load_cdf(cdf_file))

    panel.open_file("https://h/a.cdf")
    panel.open_file("https://h/a.cdf", variable="Bt")
    release.set()

    qtbot.waitUntil(lambda: panel._tabs.count() == 2)
    assert panel._tabs.widget(0)._previewed.name == "Bt"


def test_a_failed_load_keeps_the_other_downloads_in_the_status(panel, qtbot, monkeypatch):
    import threading
    import cdf_workbench.workbench as workbench
    from cdf_workbench.loader import CdfLoadError
    release = threading.Event()

    def load(source, **kw):
        if source.endswith("bad.cdf"):
            raise CdfLoadError("404 for bad.cdf")
        release.wait(10)
        raise CdfLoadError("late")
    monkeypatch.setattr(workbench, "load_cdf", load)

    panel.open_file("https://h/slow.cdf")
    panel.open_file("https://h/bad.cdf")

    qtbot.waitUntil(lambda: "404" in panel._open_page.status())
    assert "slow.cdf" in panel._open_page.status()
    release.set()


@pytest.mark.parametrize("answer, allowed, saved", [("cancel", False, False), ("discard", True, False),
                                                    ("save", True, True)])
def test_quitting_with_unsaved_tabs_asks(panel, cdf_file, qtbot, monkeypatch, answer, allowed, saved):
    asked = []
    monkeypatch.setattr(panel, "_ask_unsaved_on_quit", lambda names: asked.append(names) or answer)
    panel.open_file(cdf_file)
    _modify(panel._tabs.widget(0))

    assert panel.confirm_quit() == allowed

    assert asked == [["sample.cdf"]]
    assert _was_saved(cdf_file) == saved


def test_quitting_without_unsaved_tabs_does_not_ask(panel, cdf_file, qtbot, monkeypatch):
    monkeypatch.setattr(panel, "_ask_unsaved_on_quit", lambda names: pytest.fail("asked"))
    panel.open_file(cdf_file)
    assert panel.confirm_quit()


def test_the_quit_guard_blocks_the_main_window_close(panel, cdf_file, qtbot, monkeypatch):
    from PySide6.QtWidgets import QMainWindow
    from cdf_workbench.workbench import install_quit_guard
    window = QMainWindow()
    qtbot.addWidget(window)
    window.show()
    install_quit_guard(window, panel)
    monkeypatch.setattr(panel, "_ask_unsaved_on_quit", lambda names: "cancel")
    panel.open_file(cdf_file)
    _modify(panel._tabs.widget(0))

    window.close()
    assert window.isVisible()

    window._closing = True  # SciQLop's own second close, or --batch: no prompt
    window.close()
    assert not window.isVisible()


def test_cancel_downloads(panel, cdf_file, qtbot, monkeypatch):
    import threading
    import cdf_workbench.workbench as workbench
    from cdf_workbench.loader import DownloadCancelled, load_cdf
    started = threading.Event()

    def load(source, cancelled=None):
        started.set()
        while not cancelled():
            threading.Event().wait(0.01)
        raise DownloadCancelled(source)
    monkeypatch.setattr(workbench, "load_cdf", load)
    panel.open_file("https://h/a.cdf")
    started.wait(5)
    assert not panel._open_page._cancel.isHidden()

    panel.cancel_downloads()

    assert panel._open_page.status() == "Download cancelled."
    assert panel._open_page._cancel.isHidden()
    qtbot.wait(200)
    assert panel._tabs.count() == 1 and panel._open_page.status() == "Download cancelled."


def _enabled(panel):
    return {name: action.isEnabled() for name, action in panel._actions.items()}


def test_toolbar_follows_the_current_tab(panel, cdf_file, qtbot):
    assert set(panel._actions) == {"open", "save", "save_as", "reload", "undo", "redo", "compare", "export", "attributes", "compression", "new_variable", "check_folder"}
    assert [name for name, enabled in _enabled(panel).items() if enabled] == ["open", "check_folder"]

    panel.open_file(cdf_file)
    state = _enabled(panel)
    assert state["save_as"] and state["reload"] and state["compare"] and state["new_variable"]
    assert not state["save"] and not state["undo"] and not state["redo"]

    _modify(panel._tabs.widget(0))
    assert _enabled(panel)["save"] and _enabled(panel)["undo"]
    panel.undo_current()
    assert _enabled(panel)["redo"] and not _enabled(panel)["save"]

    panel._tabs.setCurrentWidget(panel._open_page)
    assert [name for name, enabled in _enabled(panel).items() if enabled] == ["open", "check_folder"]


def test_toolbar_menus_list_compare_targets_and_exports(panel, cdf_file, qtbot, tmp_path):
    other = str(tmp_path / "other.cdf")
    pycdfpp.save(pycdfpp.load(cdf_file), other)
    panel.open_file(cdf_file)
    panel.open_file(other)
    panel._tabs.setCurrentIndex(0)

    compare = [a.text() for a in panel._compare_menu().actions() if not a.isSeparator()]
    export = [a.text() for a in panel._export_menu().actions() if not a.isSeparator()]

    assert compare == ["other.cdf", "File…"]
    assert export == ["Structure as YAML…", "Subset of variables…", "Data of the selected variable…",
                      "ISTP problems as CSV…"]


def test_a_tab_says_where_its_file_is(panel, cdf_file, tmp_path, monkeypatch):
    panel.open_file(cdf_file)
    assert panel._tabs.tabToolTip(0) == cdf_file

    copy = str(tmp_path / "copy.cdf")
    monkeypatch.setattr(panel, "_ask_save_path", lambda name: copy)
    panel.save_tab_as(0)

    assert panel._tabs.tabToolTip(0) == copy and panel._tabs.tabText(0) == "copy.cdf"


def _recent_texts(panel):
    return [button.text() for button in panel._open_page._recent_buttons]


def test_files_opened_before_are_offered_again_latest_first(panel, cdf_file, tmp_path, qtbot):
    from cdf_workbench.workbench import CdfWorkbenchPanel
    other = tmp_path / "other.cdf"
    pycdfpp.save(pycdfpp.load(cdf_file), str(other))
    for path in (cdf_file, str(other), cdf_file):
        panel.open_file(path)
    assert _recent_texts(panel) == ["sample.cdf", "other.cdf"]

    other.unlink()
    later = CdfWorkbenchPanel()
    qtbot.addWidget(later)

    assert _recent_texts(later) == ["sample.cdf"]
    later._open_page._recent_buttons[0].click()
    assert later._tabs.count() == 2


def test_a_file_that_cannot_be_opened_is_not_remembered(panel, tmp_path):
    bad = tmp_path / "bad.cdf"
    bad.write_text("not a cdf")

    panel.open_file(str(bad))

    assert _recent_texts(panel) == []


def test_the_file_dialog_starts_where_the_last_file_was(panel, cdf_file, monkeypatch):
    from cdf_workbench import workbench
    asked = []
    monkeypatch.setattr(workbench.QFileDialog, "getOpenFileNames", lambda *args: asked.append(args[2]) or ([], ""))
    panel.open_file(cdf_file)

    panel._actions["open"].trigger()

    assert asked == [str(Path(cdf_file).parent)]


def test_istp_problems_are_exported(panel, cdf_file, tmp_path, monkeypatch):
    from cdf_workbench.lint import LintIssue, LintReport
    path = tmp_path / "istp.csv"
    monkeypatch.setattr(panel, "_ask_export_path", lambda name, filters: str(path))
    panel.open_file(cdf_file)
    view = panel._view_at(0)
    view._lint_report = None
    panel.export_istp_problems(0)
    assert not path.exists() and "not checked" in view._preview_message.text()

    view._lint_report = LintReport([LintIssue("ERROR", "no \"units\", at all", "ISTP/4.2", "Bt")])
    panel.export_istp_problems(0)

    assert path.read_text().splitlines() == ["severity,variable,problem,rule",
                                             'ERROR,Bt,"no ""units"", at all",ISTP/4.2']


def _rewrite(path, units="pT", records=4):
    cdf = pycdfpp.CDF()
    cdf.add_variable("Bt", values=np.full(records, 7.0, dtype=np.float32))
    cdf["Bt"].add_attribute("VAR_TYPE", "data")
    cdf["Bt"].add_attribute("UNITS", units)
    Path(path).write_bytes(bytes(pycdfpp.save(cdf)))


def _seen_twice(view):
    view.check_disk()
    view.check_disk()


def test_a_file_changed_on_disk_is_announced_once_it_is_written(panel, cdf_file):
    panel.open_file(cdf_file)
    view = panel._tabs.widget(0)
    view.check_disk()
    assert not view.disk_bar.isVisible()
    _rewrite(cdf_file)
    view.check_disk()
    assert not view.disk_bar.isVisible()  # maybe still being written
    view.check_disk()
    assert view.disk_bar.isVisible() and "changed on disk" in view.disk_bar.text


def test_reload_shows_the_new_file_and_keeps_the_selection(panel, cdf_file):
    panel.open_file(cdf_file, "Bt")
    view = panel._tabs.widget(0)
    _rewrite(cdf_file)
    _seen_twice(view)
    view.disk_bar.reload_button.click()
    assert view._inspector.current_variable == "Bt"
    assert view.session.document["Bt"].attributes["UNITS"].value == "pT"
    assert not view.disk_bar.isVisible()


def test_reload_asks_before_dropping_edits(panel, cdf_file, monkeypatch):
    from cdf_workbench.edits import delete_variable
    panel.open_file(cdf_file)
    view = panel._tabs.widget(0)
    view.session.apply(lambda d: delete_variable(d, "Bt"))
    monkeypatch.setattr(panel, "_confirm", lambda *a: False)
    panel.reload_tab(0)
    assert view.session.is_modified
    monkeypatch.setattr(panel, "_confirm", lambda *a: True)
    panel.reload_tab(0)
    assert not view.session.is_modified and "Bt" in view.session.document


def test_save_asks_before_replacing_a_newer_file(panel, cdf_file, monkeypatch):
    from cdf_workbench.edits import delete_variable
    panel.open_file(cdf_file)
    panel._tabs.widget(0).session.apply(lambda d: delete_variable(d, "Bt"))
    _rewrite(cdf_file)
    monkeypatch.setattr(panel, "_confirm", lambda *a: False)
    assert not panel.save_tab(0)
    assert "Bt" in dict(pycdfpp.load(cdf_file).items())
    monkeypatch.setattr(panel, "_confirm", lambda *a: True)
    assert panel.save_tab(0)
    assert "Bt" not in dict(pycdfpp.load(cdf_file).items())


def test_compare_with_the_file_on_disk(panel, cdf_file):
    from cdf_workbench.compare_view import CompareView
    panel.open_file(cdf_file)
    view = panel._tabs.widget(0)
    _rewrite(cdf_file)
    _seen_twice(view)
    view.disk_bar.compare_button.click()
    assert isinstance(panel._tabs.currentWidget(), CompareView)


def test_a_deleted_file_is_announced_and_cannot_be_reloaded(panel, cdf_file):
    import os
    panel.open_file(cdf_file)
    view = panel._tabs.widget(0)
    os.remove(cdf_file)
    _seen_twice(view)
    assert "deleted" in view.disk_bar.text and not view.disk_bar.reload_button.isEnabled()


def test_the_table_of_attributes_belongs_to_its_file(panel, cdf_file):
    from cdf_workbench.attribute_table import AttributeTable
    panel.open_file(cdf_file)
    view = panel._tabs.widget(0)
    panel.show_attribute_table(0)
    table = panel._tabs.currentWidget()
    assert isinstance(table, AttributeTable)

    panel._tabs.setCurrentWidget(view)
    panel.show_attribute_table(0)
    assert panel._tabs.currentWidget() is table and panel._tabs.count() == 3  # not a second one

    table.variable_chosen.emit("Bt")
    assert panel._tabs.currentWidget() is view and view._inspector.current_variable == "Bt"
    panel._close_tab(0)
    assert panel._tabs.count() == 1


def test_undo_and_save_work_from_the_table_and_the_comparison(panel, cdf_file):
    panel.open_file(cdf_file)
    session = panel._tabs.widget(0).session
    panel.show_attribute_table(0)
    _modify(panel._tabs.widget(0))
    assert panel._actions["undo"].isEnabled() and panel._actions["save"].isEnabled()
    panel._actions["undo"].trigger()
    assert not session.is_modified


def test_checking_a_folder_has_its_own_tab(panel, cdf_file, monkeypatch, qtbot):
    from cdf_workbench.folder_check_view import FolderCheckView
    folder = str(Path(cdf_file).parent)
    monkeypatch.setattr(panel, "_ask_folder", lambda: folder)
    assert panel._actions["check_folder"].isEnabled()  # no file needs to be open
    panel._actions["check_folder"].trigger()
    view = panel._tabs.currentWidget()
    assert isinstance(view, FolderCheckView) and not view._checker.is_running
    qtbot.waitUntil(lambda: view.files.rowCount() == 1)
    assert not panel._actions["save"].isEnabled()

    panel.check_folder(folder)
    assert panel._tabs.count() == 2  # the same tab

    view.open_requested.emit(cdf_file, "Bt")
    assert panel._tabs.currentWidget()._inspector.current_variable == "Bt"
    panel._close_tab(panel._tabs.indexOf(view))
    assert panel._tabs.count() == 2


def test_choosing_no_folder_opens_nothing(panel, monkeypatch):
    monkeypatch.setattr(panel, "_ask_folder", lambda: "")
    panel._actions["check_folder"].trigger()
    assert panel._tabs.count() == 1


def test_a_dropped_folder_is_listed_not_opened(panel, cdf_file):
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent
    from cdf_workbench.folder_check_view import FolderCheckView
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(Path(cdf_file).parent))])
    panel.dropEvent(QDropEvent(QPointF(0, 0), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    assert isinstance(panel._tabs.currentWidget(), FolderCheckView)
