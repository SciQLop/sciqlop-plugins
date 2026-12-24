"""The plots of the Fit Inspector stay readable when it shares a small window with a panel."""
from PySide6.QtWidgets import QApplication

from sciqlop_msa.fit_plots import FitPlots


def _legends_shown(widget, height):
    widget.resize(500, height)
    QApplication.processEvents()
    return {plot.legend().is_visible() for plot in (widget.flux_plot, widget.psd_plot)}


def test_legends_leave_when_they_would_cover_the_points():
    QApplication.instance() or QApplication([])
    widget = FitPlots()
    widget.show()

    assert _legends_shown(widget, 600) == {True}
    assert _legends_shown(widget, 350) == {False}
    assert _legends_shown(widget, 600) == {True}
