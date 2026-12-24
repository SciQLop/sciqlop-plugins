"""The attributes of all variables side by side: what is missing or differs is seen at once."""
import numpy as np
import pycdfpp
import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication

from cdf_workbench.attribute_table import AttributeTable, attribute_type_for, table_columns
from cdf_workbench.document import DocumentSession, from_cdf

T = pycdfpp.DataType


def _doc():
    cdf = pycdfpp.CDF()
    cdf.add_attribute("Project", ["ISTP"])
    cdf.add_variable("Epoch", np.arange(3.0), attributes={"VAR_TYPE": "support_data"})
    cdf.add_variable("B", np.ones((3, 3), dtype=np.float32), attributes={
        "UNITS": "nT", "VAR_TYPE": "data", "VALIDMIN": [np.float32(-5), np.float32(-6), np.float32(-7)]})
    cdf.add_variable("V", np.ones(3, dtype=np.int16), attributes={"VAR_TYPE": "data", "UNITS": "km/s"})
    return from_cdf(cdf)


@pytest.fixture
def table(qtbot):
    widget = AttributeTable(DocumentSession(_doc()))
    qtbot.addWidget(widget)
    return widget


def cell(table, variable, attribute):
    model = table.view.model()
    rows = [model.index(r, 0).data(Qt.EditRole) for r in range(model.rowCount())]
    columns = [model.headerData(c, Qt.Horizontal) for c in range(model.columnCount())]
    return model.index(rows.index(variable), columns.index(attribute))


def test_the_attributes_used_most_come_first():
    assert table_columns(_doc()) == ["VAR_TYPE", "UNITS", "VALIDMIN"]


def test_one_row_per_variable_with_its_type_and_size(table):
    assert cell(table, "B", "Type").data() == "CDF_REAL4" or cell(table, "B", "Type").data() == "CDF_FLOAT"
    assert cell(table, "B", "Size").data() == "3×3"
    assert cell(table, "B", "VALIDMIN").data() == "-5.0, -6.0, -7.0"


def test_a_missing_attribute_is_visible(table):
    missing = cell(table, "Epoch", "UNITS")
    assert missing.data() == "—" and missing.data(Qt.ForegroundRole) is not None
    assert missing.data(Qt.EditRole) == ""
    assert cell(table, "B", "UNITS").data(Qt.ForegroundRole) is None


def test_editing_a_cell_is_one_undoable_edit(table):
    session = table.session
    model = table.view.model()
    assert model.setData(cell(table, "V", "UNITS"), "m/s")
    assert session.document["V"].attributes["UNITS"].value == "m/s"
    session.undo()
    assert cell(table, "V", "UNITS").data() == "km/s"


def test_the_same_text_is_not_an_edit(table):
    assert not table.view.model().setData(cell(table, "V", "UNITS"), "km/s")
    assert not table.session.is_modified


def test_type_and_size_are_not_editable(table):
    assert not cell(table, "B", "Size").flags() & Qt.ItemIsEditable
    assert cell(table, "B", "UNITS").flags() & Qt.ItemIsEditable


def test_a_new_limit_gets_the_type_of_its_variable():
    doc = _doc()
    assert attribute_type_for(doc, "V", "VALIDMIN") == T.CDF_INT2
    assert attribute_type_for(doc, "V", "FILLVAL") == T.CDF_INT2
    assert attribute_type_for(doc, "Epoch", "UNITS") == doc["B"].attributes["UNITS"].type
    assert attribute_type_for(doc, "Epoch", "CATDESC") == T.CDF_CHAR


def test_a_wrong_value_is_explained_and_changes_nothing(table):
    assert not table.view.model().setData(cell(table, "V", "VALIDMIN"), "low")
    assert "'low' is not a valid INT2 value" in table.message.text() and not table.session.is_modified
    table.view.model().setData(cell(table, "V", "VALIDMIN"), "-3")
    assert table.session.document["V"].attributes["VALIDMIN"].value == [-3] and table.message.isHidden()


def _select(table, *cells):
    selection = table.view.selectionModel()
    selection.clear()
    for index in cells:
        selection.select(index, QItemSelectionModel.Select)


def test_one_value_for_several_variables_is_one_edit(table):
    _select(table, cell(table, "Epoch", "UNITS"), cell(table, "V", "UNITS"))
    table.fill_selection("s")
    units = {n: v.attributes["UNITS"].value for n, v in table.session.document.items()}
    assert units == {"Epoch": "s", "B": "nT", "V": "s"}
    table.session.undo()
    assert "UNITS" not in table.session.document["Epoch"].attributes


def test_a_value_that_fits_only_some_variables_changes_none(table):
    _select(table, cell(table, "B", "VALIDMIN"), cell(table, "V", "VALIDMIN"))
    table.fill_selection("1.5")
    assert not table.session.is_modified and "V" in table.message.text()


def test_deleting_the_selected_attributes(table):
    _select(table, cell(table, "B", "UNITS"), cell(table, "V", "UNITS"), cell(table, "Epoch", "UNITS"))
    table.delete_selection()
    assert all("UNITS" not in v.attributes for _, v in table.session.document.items())
    table.session.undo()
    assert table.session.document["B"].attributes["UNITS"].value == "nT"


def test_the_selection_is_copied_for_a_spreadsheet(table):
    _select(table, cell(table, "B", "VAR_TYPE"), cell(table, "B", "UNITS"))
    table.copy_selection()
    assert QApplication.clipboard().text() == "data\tnT"
    _select(table, cell(table, "Epoch", "VAR_TYPE"), cell(table, "Epoch", "UNITS"))
    table.copy_selection()
    assert QApplication.clipboard().text() == "support_data\t"


def test_the_filter_keeps_matching_variables(table):
    table.filter.setText("b")
    model = table.view.model()
    assert [model.index(r, 0).data() for r in range(model.rowCount())] == ["B"]


def test_columns_sort_the_variables(table):
    table.view.sortByColumn(0, Qt.DescendingOrder)
    model = table.view.model()
    assert [model.index(r, 0).data() for r in range(model.rowCount())] == ["V", "Epoch", "B"]


def test_a_new_column_for_an_attribute_no_variable_has(table):
    table.add_column("CATDESC")
    table.view.model().setData(cell(table, "B", "CATDESC"), "Magnetic field")
    assert table.session.document["B"].attributes["CATDESC"].value == "Magnetic field"


def test_the_name_of_a_global_attribute_is_refused(table):
    table.add_column("Project")
    assert "global attribute" in table.message.text() and "Project" not in table.columns


def test_renaming_from_the_table_is_not_possible(table):
    assert not cell(table, "B", "Variable").flags() & Qt.ItemIsEditable


def test_double_clicking_a_name_goes_to_the_variable(table, qtbot):
    with qtbot.waitSignal(table.variable_chosen) as signal:
        table.view.doubleClicked.emit(cell(table, "V", "Variable"))
    assert signal.args == ["V"]


def test_pasting_from_a_spreadsheet_is_one_edit(table):
    table.view.sortByColumn(0, Qt.AscendingOrder)
    table.view.setCurrentIndex(cell(table, "B", "VAR_TYPE"))
    QApplication.clipboard().setText("data\tpT\nsupport_data\ts\n")
    table.paste()
    document = table.session.document
    assert document["B"].attributes["UNITS"].value == "pT"
    assert document["Epoch"].attributes["UNITS"].value == "s"
    table.session.undo()
    assert not table.session.is_modified


def test_clearing_a_cell_by_hand_does_not_write_an_empty_attribute(table):
    assert not table.view.model().setData(cell(table, "V", "UNITS"), "")
    assert "Delete" in table.message.text() and not table.session.is_modified


def test_a_value_of_several_lines_is_not_edited_on_one(qtbot):
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", np.ones(3), attributes={"CATDESC": "one\ntwo"})
    widget = AttributeTable(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(widget)
    assert not cell(widget, "B", "CATDESC").flags() & Qt.ItemIsEditable


def test_an_empty_attribute_is_not_an_absent_one(qtbot):
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", np.ones(3), attributes={"UNITS": " "})
    cdf.add_variable("V", np.ones(3))
    widget = AttributeTable(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(widget)
    assert [cell(widget, name, "UNITS").data() for name in ("B", "V")] == ["(empty)", "—"]
    assert cell(widget, "B", "UNITS").data(Qt.EditRole) == " "


def test_names_from_a_file_are_not_markup_in_tooltips(qtbot):
    name = "<img src='x'>"
    cdf = pycdfpp.CDF()
    cdf.add_variable(name, np.ones(3), attributes={"UNITS": " "})
    cdf.add_variable("V", np.ones(3), attributes={"CATDESC": "speed"})
    widget = AttributeTable(DocumentSession(from_cdf(cdf)))
    qtbot.addWidget(widget)
    for attribute in ("UNITS", "CATDESC"):  # empty, then absent
        text = cell(widget, name, attribute).data(Qt.ToolTipRole)
        assert "<img" not in text and "&lt;img" in text
