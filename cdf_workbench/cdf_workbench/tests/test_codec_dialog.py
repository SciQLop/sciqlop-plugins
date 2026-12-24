import numpy as np
import pycdfpp

from cdf_workbench.codec_compare import CODECS, CodecResult
from cdf_workbench.codec_dialog import CodecDialog
from cdf_workbench.document import DocumentSession, from_cdf


def test_an_error_naming_a_variable_is_not_markup(qtbot):
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", np.ones(3))
    dialog = CodecDialog(DocumentSession(from_cdf(cdf)), None)
    qtbot.addWidget(dialog)
    dialog._show_result(CodecResult(CODECS[0], error="can't write <img src='x'>"))
    tips = [dialog._table.item(0, c).toolTip() for c in range(dialog._table.columnCount())]
    assert any("&lt;img" in tip for tip in tips) and not any("<img" in tip for tip in tips)
