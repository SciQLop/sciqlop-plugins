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


class _OldGraph:
    """A curve of SciQLopPlots 0.36, SciQLop 0.13: no line width, no gap threshold, no error bars."""

    def set_data(self, *_):
        pass

    set_name = set_colors = set_data


def test_a_spectrum_is_drawn_by_an_older_sciqlop(monkeypatch):
    from sciqlop_msa.moments_inspect import record_view
    from sciqlop_msa.tests.test_fit_inspector import _day

    QApplication.instance() or QApplication([])
    monkeypatch.delattr("SciQLopPlots.SciQLopPlot.error_bars", raising=False)
    widget, day = FitPlots(), _day()
    for plot in (widget.flux_plot, widget.psd_plot):
        for name in ("line", "scatter"):
            monkeypatch.setattr(plot, name, lambda *_: _OldGraph())

    widget.show_record(record_view(day.spectra, day.fits, 0, "h_plus", "legacy"), 1.0)

    assert len(widget.used_points) == 2
