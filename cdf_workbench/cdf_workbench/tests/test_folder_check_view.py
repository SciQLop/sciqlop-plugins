"""The tab about a folder: it lists the files, and reads them only when asked."""
import pytest
from PySide6.QtCore import QItemSelectionModel, Qt

from cdf_workbench.folder_check import FileResult
from cdf_workbench.folder_check_view import FolderCheckView
from cdf_workbench.lint import LintIssue


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "run"
    (folder / "sub").mkdir(parents=True)
    for name in ("a.cdf", "b.cdf", "c.cdf", "sub/d.cdf"):
        (folder / name).write_bytes(b"1234")
    return folder


@pytest.fixture
def view(qtbot, folder):
    view = FolderCheckView(str(folder))
    qtbot.addWidget(view)
    qtbot.waitUntil(lambda: view.files.rowCount() == 3)
    started = []
    view._checker.start = started.append
    view.started = started
    yield view
    view.release()


def column(table, name):
    model = table.model()
    titles = [model.headerData(c, Qt.Horizontal) for c in range(model.columnCount())]
    return [model.index(r, titles.index(name)).data() for r in range(model.rowCount())]


def path(folder, name):
    return str(folder / name)


ERROR = LintIssue("ERROR", "No UNITS", "ISTP-1", "B", "Every variable has units", "https://example.org/rule")
REMARK = LintIssue("INFO", "Gaps in time", "times", "Epoch", "2 of 10 records")


def finish(view, folder, **results):
    for name in ("a", "b", "c"):
        view._on_checked(path(folder, f"{name}.cdf"), results.get(name, FileResult()))
    view._checker.finished.emit()
    view.refresh_problems()


def test_nothing_is_read_before_the_click(view, folder):
    assert view.started == [] and not view._checker.is_running
    assert column(view.files_table, "State") == ["Not checked"] * 3
    assert view.check_button.text() == "Check these 3 files" and "3 files · 12 B" in view.status.text()
    view.check_button.click()
    assert view.started == [[path(folder, f"{n}.cdf") for n in "abc"]]
    assert view.check_button.text() == "Stop"


def test_subfolders_are_only_included_when_asked(view, qtbot):
    view.subfolders.setChecked(True)
    qtbot.waitUntil(lambda: view.files.rowCount() == 4)
    assert view.check_button.text() == "Check these 4 files" and view.started == []


def test_results_appear_as_they_come(view, folder):
    view.check_button.click()
    view._on_reading(path(folder, "a.cdf"))
    assert column(view.files_table, "State")[0] == "Reading…"
    view._on_checked(path(folder, "a.cdf"), FileResult((ERROR, REMARK)))
    view._on_checked(path(folder, "b.cdf"), FileResult(error="Failed to parse"))
    view._on_checked(path(folder, "c.cdf"), FileResult())
    assert column(view.files_table, "Errors") == ["1", "", "0"]  # nothing is known of a file that can't be read
    assert column(view.files_table, "State") == ["Checked", "Can't be read", "Checked"]
    assert "3 of 3" in view.status.text()


def test_after_stop_only_the_others_are_checked(view, folder):
    view.check_button.click()
    view._on_checked(path(folder, "a.cdf"), FileResult())
    view._on_reading(path(folder, "b.cdf"))
    view.check_button.click()
    assert column(view.files_table, "State") == ["Checked", "Not checked", "Not checked"]
    assert view.check_button.text() == "Check the 2 others"
    view.check_button.click()
    assert view.started[-1] == [path(folder, "b.cdf"), path(folder, "c.cdf")]


def test_refresh_keeps_the_results_of_files_that_did_not_change(view, folder, qtbot):
    view.check_button.click()
    finish(view, folder)
    assert view.check_button.text() == "All checked" and not view.check_button.isEnabled()
    (folder / "b.cdf").write_bytes(b"123456")
    (folder / "new.cdf").write_bytes(b"1")
    view.refresh_button.click()
    qtbot.waitUntil(lambda: view.files.rowCount() == 4)
    assert column(view.files_table, "State") == ["Checked", "Not checked", "Checked", "Not checked"]
    assert view.check_button.text() == "Check the 2 others"


def test_problems_are_grouped_and_follow_the_selected_files(view, folder):
    view.check_button.click()
    finish(view, folder, a=FileResult((ERROR, REMARK)), b=FileResult((ERROR,)))
    assert column(view.problems_table, "Files") == ["2", "1"]
    assert column(view.problems_table, "Problem") == ["No UNITS", "Gaps in time"]
    assert "3 files checked" in view.status.text() and "2 with errors" in view.status.text()
    view.files_table.selectRow(1)
    assert column(view.problems_table, "Problem") == ["No UNITS"] and "b.cdf" in view.problems_title.text()
    view.files_table.clearSelection()
    assert len(column(view.problems_table, "Problem")) == 2


def test_files_sort_by_number_of_errors(view, folder):
    finish(view, folder, a=FileResult((ERROR,) * 2), b=FileResult((ERROR,) * 10))
    view.files_table.sortByColumn(2, Qt.DescendingOrder)
    assert column(view.files_table, "File") == ["b.cdf", "a.cdf", "c.cdf"]


def test_double_click_opens_the_file(view, folder, qtbot):
    finish(view, folder, b=FileResult((ERROR,)))
    view.files_table.sortByColumn(0, Qt.DescendingOrder)
    with qtbot.waitSignal(view.open_requested) as signal:
        view.files_table.doubleClicked.emit(view.files_table.model().index(0, 0))
    assert signal.args == [path(folder, "c.cdf"), ""]
    with qtbot.waitSignal(view.open_requested) as signal:
        view.problems_table.doubleClicked.emit(view.problems_table.model().index(0, 0))
    assert signal.args == [path(folder, "b.cdf"), "B"]


def test_the_tooltip_names_the_files_as_text(view, folder):
    issue = LintIssue("ERROR", "<img src='x'>", "r", "B")
    finish(view, folder, a=FileResult((issue,)), b=FileResult((issue,)))
    model = view.problems_table.model()
    tip = model.index(0, 0).data(Qt.ToolTipRole)
    assert "a.cdf" in tip and "b.cdf" in tip and "<img" not in tip
    assert view.status.textFormat() == view.problems_title.textFormat() == Qt.PlainText


def test_only_the_severity_is_coloured(view, folder):
    finish(view, folder, a=FileResult((ERROR,)))
    model = view.problems_table.model()
    assert [model.index(0, c).data(Qt.ForegroundRole) is not None for c in range(5)] == [False, True, False, False, False]


def test_the_end_of_a_long_file_name_stays_visible(view):
    assert view.files_table.textElideMode() == Qt.ElideMiddle


def test_istp_not_checked_is_said(view, folder):
    finish(view, folder, a=FileResult(istp_checked=False))
    assert "AstraLint is not installed" in view.status.text()


def test_export_writes_relative_names(view, folder, tmp_path, monkeypatch):
    assert not view.export_button.isEnabled()
    finish(view, folder, a=FileResult((ERROR,)))
    out = tmp_path / "out.csv"
    monkeypatch.setattr(view, "_ask_path", lambda name: str(out))
    view.export_button.click()
    assert out.read_text().splitlines()[1].startswith("a.cdf,ERROR,B,No UNITS")
    monkeypatch.setattr(view, "_ask_path", lambda name: str(tmp_path / "no" / "out.csv"))
    view.export_button.click()
    assert "Can't write" in view.status.text()


def test_an_empty_folder_says_so(qtbot, tmp_path):
    view = FolderCheckView(str(tmp_path))
    qtbot.addWidget(view)
    qtbot.waitUntil(lambda: "No CDF file" in view.status.text())
    assert not view.check_button.isEnabled()
