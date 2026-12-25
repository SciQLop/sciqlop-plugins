"""Ground motion from raw counts with the full instrument response (StationXML).

Dividing by the sensitivity is only right where the instrument is flat: below its corner
it records less than the ground moved. No Qt, no SciQLop: this runs in the worker process.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from io import BytesIO

from obspy import Inventory, Stream, UTCDateTime, read_inventory
from obspy.core.inventory import Response
from speasy.core.cache import add_item, get_item

from .fdsn_client import fetch_response

KEPT_FOR = timedelta(days=7)  # data centres correct their responses now and then
TAPER = 0.05


def margin(length: timedelta, fmin: float) -> timedelta:
    """Extra data to read on each side: both the taper and the slowest waves spoil the ends."""
    return max(timedelta(seconds=2.0 / fmin), length * (1.2 * TAPER))


def _response_in(inventory: Inventory | None, seed_id: str, when: UTCDateTime) -> Response | None:
    if inventory is None:
        return None
    try:
        response = inventory.get_response(seed_id, when)
    except Exception:  # noqa: BLE001 — ObsPy raises a bare Exception when nothing matches
        return None
    return response if response.response_stages else None


def _cached(key: str) -> Inventory | None:
    xml = get_item(key)
    return None if xml is None else read_inventory(BytesIO(xml), format="STATIONXML")


def _store(key: str, inventory: Inventory) -> None:
    xml = BytesIO()
    inventory.write(xml, format="STATIONXML")
    add_item(key, xml.getvalue(), expires=KEPT_FOR)


def _response_for(nslc: tuple, when: UTCDateTime, *, routing: str, timeout_s: float) -> Response:
    seed_id = ".".join(nslc)
    key = f"sismo_response/{routing}/{seed_id}"
    response = _response_in(_cached(key), seed_id, when)
    if response is not None:
        return response
    inventory = fetch_response(nslc, routing=routing, timeout=timeout_s)
    response = _response_in(inventory, seed_id, when)
    if response is None:
        raise ValueError(f"the data centre has no instrument response for {seed_id} on {when.date}. "
                         "Untick \"Full response\" to use the sensitivity only")
    _store(key, inventory)
    return response


def _pre_filter(band: tuple[float, float], sampling_rate_hz: float) -> tuple:
    """Flat inside the band. It stops before the Nyquist frequency, where the digitiser's
    own filter lets nothing through and dividing by it would only amplify noise."""
    fmin, fmax = band
    nyquist = sampling_rate_hz / 2.0
    top = min(fmax, 0.8 * nyquist)
    return fmin / 2.0, fmin, top, min(2.0 * top, 0.9 * nyquist)


def remove_response(stream: Stream, nslc: tuple, band: tuple[float, float], *,
                    routing: str, timeout_s: float) -> Stream:
    """Counts → the instrument's input units, each gapless piece on its own."""
    out = stream.copy()
    for tr in out:
        # The start may be older than the instrument: more data than the plot shows was read.
        middle = tr.stats.starttime + (tr.stats.endtime - tr.stats.starttime) / 2
        tr.stats.response = _response_for(nslc, middle, routing=routing, timeout_s=timeout_s)
        tr.detrend("linear")
        # No water level: it would hide how much a slow motion was damped, and the
        # pre-filter already keeps the noise outside the band from being amplified.
        tr.remove_response(output="DEF", water_level=None, taper_fraction=TAPER,
                           pre_filt=_pre_filter(band, tr.stats.sampling_rate))
    return out


def trimmed(stream: Stream, start: datetime, stop: datetime) -> Stream:
    return stream.trim(UTCDateTime(start.timestamp()), UTCDateTime(stop.timestamp()))
