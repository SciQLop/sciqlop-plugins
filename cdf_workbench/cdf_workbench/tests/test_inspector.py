"""The inspector's quality line and its Plot button."""
import pycdfpp
import pytest

from cdf_workbench.inspector import CdfInspectorWidget
from cdf_workbench.quality import QualityReport
from cdf_workbench.tree_model import VariableInfo


@pytest.fixture
def inspector(qtbot):
    w = CdfInspectorWidget()
    qtbot.addWidget(w)
    w.update_variable(VariableInfo(name="B", shape=(3,), cdf_type=pycdfpp.DataType.CDF_DOUBLE, var_type="data"))
    return w


def test_quality_is_one_line_coloured_by_level(inspector):
    inspector.update_quality(QualityReport(2.5, 0.0, 1, 10))
    assert inspector._quality_line.text() == "97.5% valid · 2.5% fill · 0% out of range · 1 gap"
    assert inspector._quality_line.property("level") == "warning"


def test_plot_button_plots_in_a_new_panel(inspector, qtbot):
    with qtbot.waitSignal(inspector.plot_new_panel) as signal:
        inspector._plot.click()
    assert signal.args == ["B"]


def test_plot_menu_offers_panels_console_and_export(inspector, qtbot):
    inspector.set_panel_names(["Panel 1"])
    menu = inspector._plot_menu()
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts == ["In a new panel", "In Panel 1", "Send to console", "Export data…"]
    with qtbot.waitSignal(inspector.export_data) as signal:
        menu.actions()[-1].trigger()
    assert signal.args == ["B"]


def _row_texts(inspector):
    grid = inspector._attrs_grid
    return {grid.itemAtPosition(r, 0).widget().text(): grid.itemAtPosition(r, 1).widget()
            for r in range(grid.rowCount()) if grid.itemAtPosition(r, 0)}


def _info(**attributes):
    return VariableInfo(name="B", shape=(3,), cdf_type=pycdfpp.DataType.CDF_REAL4, var_type="data",
                        compression="CompressionType.gzip_compression",
                        all_attributes={k: [v] for k, v in attributes.items()})


def test_types_and_compression_read_as_in_the_cdf_documentation(inspector):
    inspector.update_variable(_info())

    rows = _row_texts(inspector)
    assert rows["Type:"].text() == "CDF_REAL4" and rows["Compression:"].text() == "gzip"


def test_long_attributes_wrap_and_can_be_selected(inspector):
    from PySide6.QtCore import Qt
    text = "a < b, and " * 80
    inspector.update_variable(_info(VAR_NOTES=text))

    label = _row_texts(inspector)["VAR_NOTES:"]
    assert label.text() == text and label.textFormat() == Qt.PlainText
    assert label.wordWrap() and label.textInteractionFlags() & Qt.TextSelectableByMouse


def test_every_attribute_naming_a_variable_is_a_link(inspector, qtbot):
    inspector.update_variable(_info(DELTA_PLUS_VAR="B_err", DEPEND_0="Gone", CATDESC="B_err"),
                              links={"DELTA_PLUS_VAR": "B_err"})
    rows = _row_texts(inspector)

    with qtbot.waitSignal(inspector.dependency_clicked) as signal:
        rows["DELTA_PLUS_VAR:"].linkActivated.emit("B_err")
    assert signal.args == ["B_err"]
    assert "href" not in rows["DEPEND_0:"].text() and "href" not in rows["CATDESC:"].text()


def test_a_variable_says_which_ones_use_it(inspector, qtbot):
    inspector.update_variable(_info(), used_by=["V", "N", "T1", "T2", "T3", "T4"])
    label = _row_texts(inspector)["Used by:"]

    assert "and 1 more" in label.text() and "T4" in label.toolTip()
    with qtbot.waitSignal(inspector.dependency_clicked) as signal:
        label.linkActivated.emit("N")
    assert signal.args == ["N"]


def test_the_page_of_the_file_has_no_plot_button_and_starts_with_its_facts(inspector):
    inspector.show_global_attributes({"Project": ["ISTP"]}, {"File": "/data/b.cdf"})

    assert list(_row_texts(inspector)) == ["File:", "Project:"]
    assert inspector._plot.isHidden()
    inspector.update_variable(_info())
    assert not inspector._plot.isHidden()


def _report():
    from cdf_workbench.lint import LintIssue, LintReport
    return LintReport([LintIssue("WARNING", "no units", "r1", "B"), LintIssue("ERROR", "no epoch", "r2", "V"),
                       LintIssue("ERROR", "no Project", "r3", "")])


def test_the_page_of_the_file_lists_every_istp_problem_errors_first(inspector, qtbot):
    inspector.show_global_attributes({}, {})
    inspector.set_lint_report(_report())
    tree = inspector._lint_tree
    texts = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]

    assert texts == ["Error · V: no epoch", "Error · no Project", "Warning · B: no units"]
    assert "2 errors, 1 warning" in inspector._lint_toggle.text()
    with qtbot.waitSignal(inspector.dependency_clicked) as signal:
        tree.itemClicked.emit(tree.topLevelItem(0), 0)
    assert signal.args == ["V"]
    with qtbot.assertNotEmitted(inspector.dependency_clicked):
        tree.itemClicked.emit(tree.topLevelItem(1), 0)


def test_no_istp_problem_and_no_check_do_not_look_the_same(inspector):
    from cdf_workbench.lint import LintReport
    inspector.show_global_attributes({}, {})

    inspector.set_lint_report(LintReport([]))
    fine = inspector._lint_toggle.text()
    inspector.set_lint_report(None)

    assert "no problem" in fine
    assert "not checked" in inspector._lint_toggle.text()


def test_errors_of_a_variable_come_first(qtbot):
    from cdf_workbench.lint import LintIssue, LintReport
    panel = CdfInspectorWidget()
    qtbot.addWidget(panel)
    panel.set_lint_report(LintReport([LintIssue("INFO", "i", "r", "B"), LintIssue("WARNING", "w", "r", "B"),
                                      LintIssue("ERROR", "e", "r", "B")]))
    panel._current_var = "B"

    assert [issue.severity for issue in panel._shown_issues()] == ["ERROR", "WARNING", "INFO"]


def _repeated_report():
    from cdf_workbench.lint import LintIssue, LintReport
    return LintReport([LintIssue("INFO", "B is odd", "r9", "B", "Odd variables", "https://istp.example/r9"),
                       LintIssue("ERROR", "B misses UNITS", "r1", "B", "Data needs UNITS", "https://istp.example/r1"),
                       LintIssue("ERROR", "V misses UNITS", "r1", "V", "Data needs UNITS", "https://istp.example/r1")])


def test_a_problem_shared_by_variables_is_listed_once(inspector, qtbot):
    inspector.show_global_attributes({}, {})
    inspector.set_lint_report(_repeated_report())
    tree = inspector._lint_tree
    shared = tree.topLevelItem(0)

    assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == [
        "Error · Data needs UNITS (2)", "Info · B: B is odd"]
    assert [shared.child(i).text(0) for i in range(2)] == ["B: B misses UNITS", "V: V misses UNITS"]
    with qtbot.waitSignal(inspector.dependency_clicked) as signal:
        tree.itemClicked.emit(shared.child(1), 0)
    assert signal.args == ["V"]


def test_a_problem_leads_to_the_page_of_its_rule(inspector, monkeypatch):
    from cdf_workbench import inspector as module
    opened = []
    monkeypatch.setattr(module.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    inspector.show_global_attributes({}, {})
    inspector.set_lint_report(_repeated_report())
    menu = inspector._issue_menu(inspector._lint_tree.topLevelItem(0))
    {a.text(): a for a in menu.actions()}["Read about this rule"].trigger()
    assert opened == ["https://istp.example/r1"]


def test_only_web_pages_are_opened_from_a_rule(inspector):
    from cdf_workbench.lint import LintIssue, LintReport
    inspector.show_global_attributes({}, {})
    inspector.set_lint_report(LintReport([LintIssue("ERROR", "m", "r", "", "d", "file:///etc/passwd")]))
    menu = inspector._issue_menu(inspector._lint_tree.topLevelItem(0))
    assert [a.text() for a in menu.actions()] == ["Copy"]


def _texts(inspector):
    grid = inspector._attrs_grid
    return {grid.itemAtPosition(r, 0).widget().text(): grid.itemAtPosition(r, 1).widget().text()
            for r in range(grid.rowCount()) if grid.itemAtPosition(r, 0)}


def test_each_entry_of_a_global_attribute_has_its_line(inspector):
    inspector.show_global_attributes({"TEXT": ["First line,", "second line"]}, {})
    assert _texts(inspector)["TEXT:"] == "First line,\nsecond line"


def test_how_the_file_stores_a_variable(inspector):
    from dataclasses import replace
    info = replace(_info(), size=2048, pad_value=[-1e30], records_left_out=12)
    inspector.update_variable(info)
    texts = _texts(inspector)
    assert texts["Size:"] == "2.0 KiB in memory"
    assert texts["Padding:"] == "-1e+30"
    assert texts["Left out:"] == "12 records, filled when reading"
    inspector.update_variable(replace(_info(), is_nrv=True))
    assert _texts(inspector)["Records:"] == "one for the whole file (NRV)"
    assert not {"Padding:", "Left out:"} & set(_texts(inspector))


def test_a_padding_that_is_not_text_is_shown(inspector):
    from dataclasses import replace
    inspector.update_variable(replace(_info(), pad_value=b"\xf0\xf0"))
    assert "f0" in _texts(inspector)["Padding:"]
