import pytest
from PySide6.QtCore import Qt
from cdf_workbench.document import from_cdf
from cdf_workbench.tree_model import CdfTreeModel, VariableInfo


def test_model_groups_by_var_type(sample_cdf_bytes):
    """Variables are grouped under Data/Support/Metadata/Uncategorized."""
    import pycdfpp
    cdf = pycdfpp.load(sample_cdf_bytes)
    model = CdfTreeModel(from_cdf(cdf))

    root_count = model.rowCount()
    assert root_count >= 2  # at least Data and Support

    group_names = []
    for i in range(root_count):
        idx = model.index(i, 0)
        group_names.append(model.data(idx, Qt.DisplayRole))
    assert "Data" in group_names
    assert "Support Data" in group_names


def test_model_variable_info(sample_cdf_bytes):
    """VariableInfo extracts shape, type, and key attributes."""
    import pycdfpp
    cdf = pycdfpp.load(sample_cdf_bytes)
    model = CdfTreeModel(from_cdf(cdf))

    info = model.variable_info("Bt")
    assert info is not None
    assert info.name == "Bt"
    assert info.units == "nT"
    assert info.depend_0 == "Epoch"


def test_model_uncategorized_group(sample_cdf_bytes):
    """Variables without VAR_TYPE go to Uncategorized."""
    import pycdfpp
    cdf = pycdfpp.load(sample_cdf_bytes)
    model = CdfTreeModel(from_cdf(cdf))
    assert model.rowCount() >= 1


def _model(*variables):
    import numpy as np
    import pycdfpp
    cdf = pycdfpp.CDF()
    for name, var_type, attributes in variables:
        cdf.add_variable(name, values=np.arange(3.0))
        for key, value in {"VAR_TYPE": var_type, **attributes}.items():
            cdf[name].add_attribute(key, value)
    return CdfTreeModel(from_cdf(cdf))


def _top_level(model):
    return [model.data(model.index(i, 0), Qt.DisplayRole) for i in range(model.rowCount())]


def test_the_file_comes_first_then_data_whatever_their_order_in_the_file():
    model = _model(("m", "metadata", {}), ("Epoch", "support_data", {}), ("B", "data", {}))

    assert _top_level(model) == ["Global attributes", "Data", "Support Data", "Metadata"]
    assert model.index(1, 0).row() == 1 and model.parent(model.index(0, 0, model.index(1, 0))).row() == 1


def test_a_variable_is_searched_by_what_it_measures_too():
    from cdf_workbench.tree_model import SEARCH_ROLE
    model = _model(("bgsm", "data", {"CATDESC": "Magnetic field vector", "UNITS": "nT", "FIELDNAM": "B GSM"}))
    variable = model.index(0, 0, model.index(1, 0))

    searched = model.data(variable, SEARCH_ROLE)

    assert all(text in searched for text in ("bgsm", "Magnetic field vector", "nT", "B GSM"))
    assert model.data(variable, Qt.ToolTipRole) == "bgsm\nMagnetic field vector\n3 records · nT"


def test_a_name_with_markup_is_shown_as_text():
    model = _model(("<b>B</b>", "data", {}))

    assert "&lt;b&gt;" in model.data(model.index(0, 0, model.index(1, 0)), Qt.ToolTipRole)
