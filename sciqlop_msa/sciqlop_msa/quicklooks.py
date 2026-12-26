"""Ready-made MSA panels: what each one shows, and how it is drawn."""
from dataclasses import dataclass, field
from functools import partial

from PySide6.QtCore import QTimer

from .flybys import Flyby, flybys, jump
from .moments_fit import MODEL_CHOICES, POPULATIONS_OF, SPECIES_LABELS

_L1 = "speasy/archive/BepiColombo/MSA/L1_Low_ECounts_Moments_TOF/bc_mmo_mppe_msa_l1_l_ecounts_moments_tof"
_L2 = "speasy/archive/BepiColombo/MSA/L2pre_Low_EFlux_Moments_TOF/bc_mmo_mppe_msa_l2pre_l_eflux_moments_tof"

# From the weakest signal there is (1 compressed count, 13 counts) to the strongest seen in the last three
# flybys with a clear signal (3.6e8). The same for every species, so that their colours compare.
_FLUX_RANGE = (1e4, 4e8)
_COUNTS_RANGE = (10.0, 4e5)
_COMPRESSED_COUNTS_RANGE = (1.0, 200.0)
# By position in a plot, so that a model keeps its colour. Readable on light and dark backgrounds.
_CURVE_COLORS = ("#3b82f6", "#f97316", "#16a34a", "#ef4444", "#a855f7", "#0ea5a4")


@dataclass(frozen=True)
class Curve:
    path: str
    label: str = ""  # empty: the product's own name
    inputs: dict = field(default_factory=dict)
    color: str = ""  # empty: by its position in the plot
    has_errors: bool = False  # path + "_errors" is the same product with its error bars


@dataclass(frozen=True)
class Row:
    curves: tuple
    color_range: "tuple | None" = None  # set for a spectrogram


def _spectrograms(path: str, what: str, color_range: tuple) -> tuple:
    return tuple(Row((Curve(path.format(species=species), f"{label} {what}"),), color_range)
                 for species, label in SPECIES_LABELS.items())


def _flux_row(species: str) -> Row:
    return Row((Curve(f"{_L2}/diff_dir_en_flux_{species}", f"{SPECIES_LABELS[species]} energy flux"),), _FLUX_RANGE)


def _moment(species: str, moment: str, label: str = "", color: str = "", **inputs) -> Curve:
    return Curve(f"msa/moments_fit/{species}/{moment}", label, inputs, color)


def _moment_with_errors(species: str, moment: str, label: str) -> Curve:
    return Curve(f"msa/moments_fit/{species}/{moment}", label, has_errors=True)


def moment_rows(species: str) -> tuple:
    return (_flux_row(species),
            Row((_moment_with_errors(species, "density", f"{SPECIES_LABELS[species]} density"),)),
            Row((_moment_with_errors(species, "T_c", "Core"), _moment_with_errors(species, "T_hot", "Hot"))))


def model_rows(species: str) -> tuple:
    def row(moment: str, models: list) -> Row:
        return Row(tuple(_moment(species, moment, label, color, model=model) for label, model, color in models))

    models = [(label, model, color) for (label, model), color in zip(MODEL_CHOICES.items(), _CURVE_COLORS)]
    with_a_hot_population = [m for m in models if m[1] == "auto" or len(POPULATIONS_OF[m[1]]) > 1]
    return _flux_row(species), row("density", models), row("T_c", models), row("T_hot", with_a_hot_population)


def _all_species_rows() -> tuple:
    return (_flux_row("total"),
            *(Row(tuple(_moment(species, moment) for species in SPECIES_LABELS)) for moment in ("density", "T_c")))


_SPECTRA = {
    "Energy flux": _spectrograms(_L2 + "/diff_dir_en_flux_{species}", "energy flux", _FLUX_RANGE),
    "Counts": _spectrograms(_L1 + "/{species}_counts_corrected", "counts", _COUNTS_RANGE),
    "Counts as sent by MSA (compressed)": _spectrograms(_L1 + "/{species}_counts_raw", "compressed counts", _COMPRESSED_COUNTS_RANGE),
}
_MOMENTS = {"Fitted moments: all species": _all_species_rows(),
            **{f"Fitted moments: {label}": moment_rows(species) for species, label in SPECIES_LABELS.items()}}
_MODELS = {f"Compare fit models: {label}": model_rows(species) for species, label in SPECIES_LABELS.items()}

QUICKLOOKS = {**_SPECTRA, **_MOMENTS, **_MODELS}
MENU = {"Spectra": tuple(_SPECTRA), "Fitted moments": tuple(_MOMENTS), "Compare fit models": tuple(_MODELS)}


def create_quicklook(name: str, flyby: "Flyby | None" = None):
    from SciQLop.user_api.plot import create_plot_panel

    panel = create_plot_panel()
    jump(panel, flyby or flybys()[-1])
    for row in QUICKLOOKS[name]:
        _draw_row(panel, row)
    return panel


def _draw_row(panel, row: Row) -> None:
    plot = None
    for curve, color in zip(row.curves, _CURVE_COLORS):
        color = curve.color or color
        inputs = {"product_inputs": curve.inputs} if curve.inputs else {}
        with_errors = curve.has_errors and _can_draw_error_bars()
        path = f"{curve.path}_errors" if with_errors else curve.path
        plot, graph = panel.plot_product(path, -1 if plot is None else len(panel.plots) - 1, **inputs)
        _rename(graph, curve.label)
        if row.color_range:
            style = partial(_use_log_colors, plot, graph, row.color_range)
        else:
            style = partial(_show_error_bars if with_errors else _show_points, graph, color)
        _style_at_first_data(graph, style)


def _style_at_first_data(graph, style) -> None:
    """A graph has no line to style before its first data, and SciQLop fits the colours to it just after:
    hence the timer, which runs once that fit is done."""
    changed = getattr(graph._impl, "data_changed", None)
    if changed is None:
        style()
        return

    def restyle():
        if style():
            changed.disconnect(on_data)

    def on_data(*_):
        QTimer.singleShot(0, graph._impl, restyle)

    changed.connect(on_data)


# SciQLop 0.13 and 0.14 apply the colour scale of the file at no fixed moment after the first data.
_FILE_COLORS_APPLIED_MS = 500


def _use_log_colors(plot, graph, color_range: tuple) -> bool:
    from SciQLop.user_api.plot import ScaleType

    def apply():
        plot.set_axis_scale("z", ScaleType.Logarithmic)
        plot.set_axis_range("z", *color_range)

    apply()
    QTimer.singleShot(_FILE_COLORS_APPLIED_MS, graph._impl, apply)
    return True


def _can_draw_error_bars() -> bool:  # SciQLop 0.15
    from SciQLopPlots import SciQLopLineGraph

    return hasattr(SciQLopLineGraph, "set_error_bars")


def _show_error_bars(graph, color: str) -> bool:
    """user_api has no error bars yet. The product's columns are the value, then its two bounds."""
    from SciQLopPlots import GraphLineStyle, GraphMarkerShape

    graph.color = color
    if graph.color is None:
        return False
    graph.marker_color, graph.marker_size = color, 5
    impl = graph._impl
    impl.set_error_bars(0, 1, 2, 4.0)
    impl.set_column_marker_shape(0, GraphMarkerShape.FilledCircle)
    for bound in (1, 2):
        impl.set_column_line_style(bound, GraphLineStyle.NoLine)
    return True


def _show_points(graph, color: str) -> bool:
    """Most records have no accepted fit: a lone one has no neighbour to draw a line to."""
    if not hasattr(graph, "marker"):  # SciQLop 0.15
        return True
    from SciQLop.user_api.plot import MarkerShape

    graph.color, graph.marker_color = color, color
    graph.marker, graph.marker_size = MarkerShape.FilledCircle, 5
    return graph.marker is not None


def _rename(graph, label: str) -> None:
    """user_api names a product's graph after the product, and cannot rename it."""
    if label:
        graph._impl.set_name(label)
