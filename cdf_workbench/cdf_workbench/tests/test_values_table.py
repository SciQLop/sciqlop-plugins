"""The table of values as the file holds them."""
import numpy as np
import pycdfpp
import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication

from cdf_workbench.values_table import ValuesModel, ValuesTable


def _cells(model):
    return [[model.data(model.index(r, c)) for c in range(model.columnCount())] for r in range(model.rowCount())]


def _header(model, orientation):
    count = model.columnCount() if orientation == Qt.Horizontal else model.rowCount()
    return [model.headerData(i, orientation) for i in range(count)]


TIMES = np.array(["2020-01-01T00:00:00", "2020-01-01T00:00:00.5"], dtype="datetime64[ns]")
FIELD = np.array([[1.5, -1e31, 0.1], [np.nan, 900.0, 3.0]], dtype=np.float32)


def test_one_row_per_record_with_its_time_and_one_column_per_component():
    model = ValuesModel(FIELD, times=TIMES, labels=["Bx", "By", "Bz"])

    assert _cells(model) == [["1.5", "-1e+31", "0.1"], ["nan", "900.0", "3.0"]]
    assert _header(model, Qt.Horizontal) == ["Bx", "By", "Bz"]
    assert _header(model, Qt.Vertical) == ["2020-01-01T00:00:00.000000000", "2020-01-01T00:00:00.500000000"]


def test_without_times_rows_are_numbered_from_zero_like_the_records():
    model = ValuesModel(np.arange(3), labels=["n"])

    assert _header(model, Qt.Vertical) == ["0", "1", "2"]


def test_missing_and_out_of_range_values_are_told_apart():
    model = ValuesModel(FIELD, fill_value=-1e31, valid_max=500.0)
    tips = [[model.data(model.index(r, c), Qt.ToolTipRole) for c in range(3)] for r in range(2)]

    assert tips == [[None, "Missing (FILLVAL)", None], ["Missing (NaN)", "Outside VALIDMIN and VALIDMAX", None]]
    brushes = [model.data(model.index(r, c), Qt.ForegroundRole) for r, c in ((0, 1), (1, 1), (0, 0))]
    assert len({b.color().name() if b else None for b in brushes}) == 3


def test_the_axes_of_a_distribution_are_named_in_the_columns():
    model = ValuesModel(np.arange(24).reshape(2, 3, 4))

    assert model.columnCount() == 12
    assert model.headerData(5, Qt.Horizontal) == "1, 1"
    assert model.data(model.index(1, 5)) == "17"


def test_a_table_kept_in_a_single_record_is_shown_as_that_table():
    """RGBColorTable (1, 3, 256): no time, three rows of 256 values."""
    model = ValuesModel(np.arange(768).reshape(1, 3, 256))

    assert (model.rowCount(), model.columnCount()) == (3, 256)


def test_labels_read_downwards_and_as_text():
    model = ValuesModel(np.array([[b"Bx GSE ", "Bé".encode()]]))

    assert _cells(model) == [["Bx GSE "], ["Bé"]]


def test_times_are_readable():
    model = ValuesModel(TIMES)

    assert _cells(model)[1] == ["2020-01-01T00:00:00.500000000"]


def test_the_next_problem_is_found_after_the_current_cell_and_again_from_the_top():
    model = ValuesModel(FIELD, fill_value=-1e31, valid_max=500.0)

    found = [model.next_problem(row, column) for row, column in ((0, 0), (0, 1), (1, 0), (1, 1))]

    assert found == [(0, 1), (1, 0), (1, 1), (0, 1)]
    assert ValuesModel(np.ones(3)).next_problem(0, 0) is None


@pytest.fixture
def table(qtbot):
    widget = ValuesTable()
    qtbot.addWidget(widget)
    widget.show_model(ValuesModel(FIELD, times=TIMES, labels=["Bx", "By", "Bz"], fill_value=-1e31, valid_max=500.0))
    return widget


def test_the_table_says_what_it_holds_and_walks_through_the_problems(table):
    assert table.summary.text() == "2 rows × 3 columns · 2 missing · 1 out of range"

    visited = []
    for _ in range(3):
        table.next_button.click()
        visited.append((table.view.currentIndex().row(), table.view.currentIndex().column()))

    assert visited == [(0, 1), (1, 0), (1, 1)]


def test_the_button_is_off_when_nothing_is_wrong(table):
    table.show_model(ValuesModel(np.ones(3)))

    assert not table.next_button.isEnabled()
    assert table.summary.text() == "3 rows × 1 column"


def test_the_selection_is_copied_for_a_spreadsheet(table, qtbot):
    view = table.view
    for row, column in ((0, 0), (0, 1), (1, 0), (1, 1)):
        view.selectionModel().select(view.model().index(row, column), QItemSelectionModel.Select)

    qtbot.keyClick(view, Qt.Key_C, Qt.ControlModifier)

    assert QApplication.clipboard().text() == "1.5\t-1e+31\nnan\t900.0"


def test_a_selection_too_big_to_copy_is_refused_with_the_way_out(table, qtbot):
    table.show_model(ValuesModel(np.zeros((600_000, 1))))
    table.view.selectAll()

    qtbot.keyClick(table.view, Qt.Key_C, Qt.ControlModifier)

    assert "Export data" in table.summary.text()


def test_a_long_gap_is_one_problem_per_column():
    field = np.ones((1000, 2))
    field[100:900] = np.nan
    model = ValuesModel(field)

    assert model.next_problem(0, 0) == (100, 0)
    assert model.next_problem(100, 0) == (100, 1)
    assert model.next_problem(100, 1) == (100, 0)


def test_columns_are_as_wide_as_their_titles(table):
    title = "Parallel temperature of the low energy ions"
    table.show_model(ValuesModel(np.ones((3, 1)), labels=[title]))

    assert table.view.columnWidth(0) >= table.view.horizontalHeader().fontMetrics().horizontalAdvance(title)


def test_a_long_table_shows_quickly(table):
    """Qt measures 1000 rows of every column unless told otherwise: 5 s for a spectrogram."""
    import time
    table.resize(800, 400)
    table.show()
    start = time.monotonic()

    table.show_model(ValuesModel(np.random.rand(5000, 32)))

    assert time.monotonic() - start < 0.5
