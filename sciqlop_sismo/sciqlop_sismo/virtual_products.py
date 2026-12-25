"""Radio-like live virtual-product registration for sismo.

Each channel registers its waveform/raw/spectrogram products with the
per-kind metadata/labels/display names SciQLop's product tree needs, and
`out_of_process=True` so the fetch/filter/STFT work runs in SciQLop's
worker process instead of the GUI thread.

`create_virtual_product` takes neither `metadata` nor `out_of_process`,
so the default factory constructs the `Easy*` providers directly (same
as radio's `make_rich_vp`). Tests inject a fake `vp_factory`.
"""

from __future__ import annotations

import logging
from typing import Annotated, Optional

from .stream_to_variable import power_units
from .worker import UNIT_LABELS, physical_units

# Module-level: SciQLop resolves the callback's annotations in this module's globals, and
# silently drops the knobs when a name is missing.
try:
    from SciQLop.user_api.knobs import Knob
except ImportError:  # headless tests
    class Knob:  # type: ignore[no-redef]
        def __init__(self, **kwargs):
            pass

log = logging.getLogger(__name__)

BandMin = Annotated[float, Knob(min=0.001, max=500.0, step=0.01, unit="Hz", label="Filter from",
                                description="Low corner of the band-pass filter")]
BandMax = Annotated[float, Knob(min=0.001, max=500.0, step=0.5, unit="Hz", label="Filter to",
                                description="High corner of the band-pass filter")]
FullResponse = Annotated[bool, Knob(
    label="Full response",
    description="Remove the whole instrument response instead of dividing by the sensitivity. It matters "
                "for motions slower than the instrument was made for. The lower \"Filter from\" is, the "
                "more slow noise is amplified too.")]

KIND_PATHS = ("waveform", "raw", "spectrogram")


def _require_known_kind(kind: str) -> str:
    if kind not in KIND_PATHS:
        raise ValueError(f"unknown kind: {kind!r} (expected one of {KIND_PATHS})")
    return kind


def sismo_metadata_for(kind: str, record: dict) -> dict:
    """Flat primitives-only metadata for one channel kind."""
    _require_known_kind(kind)
    meta = {
        "provider": "sismo",
        "kind": kind,
        "network": record["network"],
        "station": record["station"],
        "location": record["location"],
        "channel": record["channel"],
        "routing": record["routing"],
        "sampling_rate_hz": float(record["sampling_rate_hz"]),
        "description": (
            f"Seismic {kind} "
            f"{record['network']}/{record['station']}/{record['location']}.{record['channel']}"
        ),
    }
    if kind == "spectrogram":
        meta["DISPLAY_TYPE"] = "spectrogram"
    else:
        meta["DISPLAY_TYPE"] = "timeseries"
    return meta


def hint_spec(kind: str, record: dict) -> dict:
    """Axis labels and scales (SciQLop's PlotHints as plain data)."""
    units = physical_units(record.get("sensitivity"), record.get("input_units"))
    if kind == "spectrogram":
        return {"display_type": "spectrogram",
                "y2": {"label": "frequency", "unit": "Hz", "scale": "linear"},
                "z": {"label": "power", "unit": power_units(units), "scale": "linear"}}
    label, unit = ("raw", "counts") if kind == "raw" else ("filtered", units)
    return {"display_type": "line", "y": {"label": label, "unit": unit}}


def sismo_labels_for(kind: str, record: dict) -> Optional[list]:
    """Scalar kinds need exactly one label; spectrogram needs none."""
    _require_known_kind(kind)
    if kind == "spectrogram":
        return None
    return ["{network}.{station}.{location}.{channel}".format(**record)]


def sismo_display_name_for(kind: str, record: dict) -> str:
    _require_known_kind(kind)
    return (
        f"{record['network']}/{record['station']}/"
        f"{record['location']}.{record['channel']} {kind}"
    )


def _has_full_response(snapshot: dict) -> bool:
    """Only for the units ObsPy returns as they are: it silently converts nm/s to m/s, 1e9 away
    from what the axis says. A local file has no response to ask for."""
    return (physical_units(snapshot["sensitivity"], snapshot["input_units"]) in UNIT_LABELS.values()
            and not snapshot["routing"].startswith("local:"))


def build_live_callback(kind: str, **snapshot):
    """Worker-safe live callback: a module-local closure over plain snapshot
    data only — no provider/Qt/VP capture.

    The closure (not `functools.partial`) carries
    `__module__ == "sciqlop_sismo.virtual_products"`, so SciQLop groups
    sismo remote products under a per-plugin worker instead of core
    SciQLop. Core transports callbacks with cloudpickle.

    `snapshot` carries nslc, routing, sampling_rate_hz, path (absolutized
    for local ingest, else None), bandpass_min_hz, bandpass_max_hz and
    fetch_timeout_s, all frozen at registration.
    """
    _require_known_kind(kind)
    from .worker import sismo_worker_callback

    frozen = dict(
        nslc=tuple(snapshot["nslc"]),
        kind=kind,
        routing=snapshot["routing"],
        sampling_rate_hz=float(snapshot["sampling_rate_hz"]),
        path=snapshot.get("path"),
        bandpass_min_hz=float(snapshot.get("bandpass_min_hz", 0.01)),
        bandpass_max_hz=float(snapshot.get("bandpass_max_hz", 10.0)),
        fetch_timeout_s=snapshot.get("fetch_timeout_s", 120),
        sensitivity=snapshot.get("sensitivity"),
        input_units=snapshot.get("input_units"),
    )
    if kind == "raw":
        def sismo_live_callback(start: float, stop: float):
            return sismo_worker_callback(start, stop, **frozen)
    elif not _has_full_response(frozen):
        def sismo_live_callback(start: float, stop: float,
                                band_min_hz: BandMin = frozen["bandpass_min_hz"],
                                band_max_hz: BandMax = frozen["bandpass_max_hz"]):
            band = dict(bandpass_min_hz=band_min_hz, bandpass_max_hz=band_max_hz)
            return sismo_worker_callback(start, stop, **{**frozen, **band})
    else:
        def sismo_live_callback(start: float, stop: float,
                                band_min_hz: BandMin = frozen["bandpass_min_hz"],
                                band_max_hz: BandMax = frozen["bandpass_max_hz"],
                                full_response: FullResponse = False):
            band = dict(bandpass_min_hz=band_min_hz, bandpass_max_hz=band_max_hz)
            return sismo_worker_callback(start, stop, **{**frozen, **band}, full_response=full_response)

    return sismo_live_callback


def _default_vp_factory(
    path,
    callback,
    vp_type,
    *,
    metadata=None,
    labels=None,
    out_of_process=False,
    display_name=None,
    hints=None,
):
    """Direct `Easy*` construction: `create_virtual_product` accepts neither
    `metadata` nor `out_of_process`.

    Core drops `display_name` for Scalar products (spectrogram keeps it),
    matching radio/core behavior — hence `EasyScalar` takes no
    `display_name` while `EasySpectrogram` does."""
    from SciQLop.components.plotting.backend.easy_provider import (
        EasyScalar,
        EasySpectrogram,
    )
    from SciQLop.core.plot_hints import PlotHints
    from SciQLop.user_api.virtual_products import VirtualProductType

    # Out-of-process results come back as bare arrays, so SciQLop cannot read units and
    # labels off the variable: they must be declared on the product.
    class DeclaredHints:
        def plot_hints(self, node):
            return PlotHints.model_validate(hints or {})

    class SismoScalar(DeclaredHints, EasyScalar):
        pass

    class SismoSpectrogram(DeclaredHints, EasySpectrogram):
        pass

    if vp_type == VirtualProductType.Scalar:
        if not labels:
            raise ValueError("Scalar requires labels=[<one_label>]")
        return SismoScalar(
            path,
            callback,
            component_name=labels[0],
            metadata=metadata or {},
            out_of_process=out_of_process,
        )
    if vp_type == VirtualProductType.Spectrogram:
        return SismoSpectrogram(
            path,
            callback,
            metadata=metadata or {},
            out_of_process=out_of_process,
            display_name=display_name,
        )
    raise ValueError(f"unknown VirtualProductType: {vp_type!r}")


def register_channel_virtual_products(
    record: dict,
    *,
    kinds=KIND_PATHS,
    vp_factory=None,
    out_of_process: bool = True,
) -> dict:
    """Register one live virtual product per kind. Returns path → VP.

    Raises ImportError when SciQLop's virtual-products API isn't importable
    (headless) — the caller skips registration then. Raises ValueError for
    an unknown kind.
    """
    from SciQLop.user_api.virtual_products import VirtualProductType

    if vp_factory is None:
        vp_factory = _default_vp_factory
    net, sta, loc, chan = (
        record["network"],
        record["station"],
        record["location"],
        record["channel"],
    )
    snapshot = dict(
        nslc=(net, sta, loc, chan),
        routing=record["routing"],
        sampling_rate_hz=record["sampling_rate_hz"],
        path=record.get("path"),
        bandpass_min_hz=record.get("bandpass_min_hz", 0.01),
        bandpass_max_hz=record.get("bandpass_max_hz", 10.0),
        fetch_timeout_s=record.get("fetch_timeout_s", 120),
        sensitivity=record.get("sensitivity"),
        input_units=record.get("input_units"),
    )
    vp_types = {
        "waveform": VirtualProductType.Scalar,
        "raw": VirtualProductType.Scalar,
        "spectrogram": VirtualProductType.Spectrogram,
    }
    registered = {}
    for kind in kinds:
        _require_known_kind(kind)
        path = f"sismo/{net}/{sta}/{loc}.{chan}/{kind}"
        try:
            vp = vp_factory(
                path,
                build_live_callback(kind, **snapshot),
                vp_types[kind],
                metadata=sismo_metadata_for(kind, record),
                labels=sismo_labels_for(kind, record),
                out_of_process=out_of_process,
                display_name=sismo_display_name_for(kind, record),
                hints=hint_spec(kind, record),
            )
        except Exception:  # noqa: BLE001
            log.exception("sismo VP registration failed for %s", path)
            continue
        registered[path] = vp
    return registered
