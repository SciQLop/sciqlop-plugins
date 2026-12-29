"""Thin wrapper around ObsPy's FDSN clients.

`routing` is a string:
  - "iris-federator" or "eida-routing" → `RoutingClient`
  - any other value (e.g. "IRIS", "RESIF", "GEOFON") → `Client`
"""
from __future__ import annotations

import copy
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Optional, Tuple

from obspy import Inventory, Stream, UTCDateTime
from obspy.clients.fdsn import Client, RoutingClient
from obspy.clients.fdsn.header import FDSNNoDataException

log = logging.getLogger(__name__)

_KNOWN_ROUTERS = {"iris-federator", "eida-routing"}


def is_router(routing: str) -> bool:
    return routing.lower() in _KNOWN_ROUTERS


def _client_for(routing: str, timeout: float | None = None):
    if is_router(routing):
        return RoutingClient(routing.lower(), timeout=timeout) if timeout else RoutingClient(routing.lower())
    return Client(routing, timeout=timeout) if timeout else Client(routing)


def _to_utc(dt: datetime) -> UTCDateTime:
    return UTCDateTime(dt.timestamp())


def fetch_stream(
    nslc: Tuple[str, str, str, str],
    start_time: datetime,
    end_time: datetime,
    routing: str = "iris-federator",
    timeout: float | None = None,
    *,
    allow_empty: bool = False,
) -> Stream:
    """Fetch waveforms for one NSLC tuple.

    `FDSNNoDataException` means a server said there is no data. An empty stream does
    not: ObsPy's routers answer one when a data centre is down or times out. It raises
    here unless `allow_empty`, for callers that tell the two apart themselves.
    """
    net, sta, loc, chan = nslc
    client = _client_for(routing, timeout=timeout)
    stream = client.get_waveforms(
        network=net, station=sta, location=loc, channel=chan,
        starttime=_to_utc(start_time), endtime=_to_utc(end_time),
    )
    if len(stream) == 0 and not allow_empty:
        raise RuntimeError(
            f"no data returned for {net}.{sta}.{loc}.{chan} "
            f"between {start_time.isoformat()} and {end_time.isoformat()} (routing={routing})"
        )
    return stream


def search_stations(
    network: str, station: str, location: str, channel: str,
    start_time: datetime, end_time: datetime,
    routing: str = "iris-federator",
    timeout: float | None = None,
    *,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    min_radius_deg: Optional[float] = None,
    max_radius_deg: Optional[float] = None,
):
    """Query the FDSN station service at channel level."""
    client = _client_for(routing, timeout=timeout)
    kwargs = dict(
        network=network, station=station, location=location, channel=channel,
        starttime=_to_utc(start_time), endtime=_to_utc(end_time),
        level="channel",
    )
    if latitude is not None and longitude is not None:
        kwargs["latitude"] = latitude
        kwargs["longitude"] = longitude
    if min_radius_deg is not None:
        kwargs["minradius"] = min_radius_deg
    if max_radius_deg is not None:
        kwargs["maxradius"] = max_radius_deg
    return client.get_stations(**kwargs)


def fetch_response(nslc: Tuple[str, str, str, str], routing: str = "iris-federator",
                   timeout: float | None = None) -> Inventory:
    """Every instrument response one channel ever had."""
    net, sta, loc, chan = nslc
    return _client_for(routing, timeout=timeout).get_stations(
        network=net, station=sta, location=loc or "--", channel=chan, level="response")


PROBE = timedelta(seconds=60)


def _probe_windows(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """simplify: three short slices (start, middle, end) stand in for a long window, so a
    channel with data only between them is hidden. Upgrade path: query fdsnws-availability
    per data centre where one exists (EarthScope retired theirs, the federator routes none)."""
    if end - start <= 3 * PROBE:
        return [(start, end)]
    middle = start + (end - start) / 2
    return [(start, start + PROBE), (middle, middle + PROBE), (end - PROBE, end)]


def _channel_codes(inv: Inventory) -> list[tuple[str, str, str, str]]:
    return [(n.code, s.code, c.location_code, c.code) for n in inv for s in n for c in s]


def _keep_channels(inv: Inventory, codes: set) -> Inventory:
    kept = copy.deepcopy(inv)
    for net in kept:
        for sta in net:
            sta.channels = [c for c in sta if (net.code, sta.code, c.location_code, c.code) in codes]
        net.stations = [sta for sta in net if sta.channels]
    kept.networks = [net for net in kept if net.stations]
    return kept


# simplify: beyond, nothing is checked. An archive takes about 15 s for 10 channels and gives up after 60 s.
MOST_CHECKED, _GROUP, _AT_ONCE = 60, 15, 4


def _codes_with_data(codes: list, start: datetime, end: datetime, routing: str,
                     timeout: float | None) -> Optional[set]:
    """Those that return samples, or None when nobody could say: a router answers nothing at all
    for a data centre that is down or too slow."""
    bulk = [(*code, _to_utc(a), _to_utc(b)) for code in codes for a, b in _probe_windows(start, end)]
    try:
        stream = _client_for(routing, timeout=timeout).get_waveforms_bulk(bulk)
    except FDSNNoDataException:
        return set()
    except Exception:  # noqa: BLE001 — a group that fails must not hide its channels, nor the other groups
        log.warning("could not check which of %d channels have data", len(codes), exc_info=True)
        return None
    if len(stream) == 0 and is_router(routing):
        return None
    return {(tr.stats.network, tr.stats.station, tr.stats.location, tr.stats.channel) for tr in stream}


def drop_channels_without_data(inv: Inventory, start: datetime, end: datetime, routing: str,
                               timeout: float | None = None) -> tuple[Inventory, int, int]:
    """(channels worth showing, how many were dropped, how many are shown without knowing).

    The station service filters on metadata epochs only: a channel can be "installed"
    for the window while its data centre serves no samples (restricted or never
    archived — e.g. most CB channels through the federator). Routed bulk dataselect
    requests are the only check every data centre answers."""
    codes = _channel_codes(inv)
    if len(codes) > MOST_CHECKED:
        return inv, 0, len(codes)
    groups = [codes[i:i + _GROUP] for i in range(0, len(codes), _GROUP)]
    with ThreadPoolExecutor(_AT_ONCE) as pool:
        answers = list(pool.map(lambda group: _codes_with_data(group, start, end, routing, timeout), groups))
    unknown = {code for group, answer in zip(groups, answers) if answer is None for code in group}
    kept = unknown.union(*(answer for answer in answers if answer is not None))
    return _keep_channels(inv, kept), len(set(codes) - kept), len(unknown)


def search_events(
    start_time: datetime, end_time: datetime,
    *,
    min_magnitude: Optional[float] = None,
    min_lat: Optional[float] = None, max_lat: Optional[float] = None,
    min_lon: Optional[float] = None, max_lon: Optional[float] = None,
    latitude: Optional[float] = None, longitude: Optional[float] = None,
    min_radius_deg: Optional[float] = None, max_radius_deg: Optional[float] = None,
    provider: str = "USGS",
    timeout: float | None = None,
):
    """Query an FDSN event service. `provider` is an FDSN-event center."""
    client = Client(provider, timeout=timeout) if timeout else Client(provider)
    kwargs = dict(starttime=_to_utc(start_time), endtime=_to_utc(end_time))
    if min_magnitude is not None:
        kwargs["minmagnitude"] = min_magnitude
    if min_lat is not None: kwargs["minlatitude"] = min_lat
    if max_lat is not None: kwargs["maxlatitude"] = max_lat
    if min_lon is not None: kwargs["minlongitude"] = min_lon
    if max_lon is not None: kwargs["maxlongitude"] = max_lon
    if latitude is not None: kwargs["latitude"] = latitude
    if longitude is not None: kwargs["longitude"] = longitude
    if min_radius_deg is not None: kwargs["minradius"] = min_radius_deg
    if max_radius_deg is not None: kwargs["maxradius"] = max_radius_deg
    return client.get_events(**kwargs)
