"""What the tabs share about a channel: its description as a plain dict, and adding it."""
from __future__ import annotations

from datetime import datetime, timezone


def channel_row(net, sta, chan) -> dict:
    """One channel of an ObsPy inventory."""
    sensitivity = getattr(chan.response, "instrument_sensitivity", None)
    return {
        "network": net.code, "station": sta.code,
        "latitude": sta.latitude, "longitude": sta.longitude,
        "location": chan.location_code, "channel": chan.code,
        "sample_rate": float(chan.sample_rate or 0.0),
        "start_date": chan.start_date, "end_date": chan.end_date,
        "sensitivity": getattr(sensitivity, "value", None),
        "input_units": getattr(sensitivity, "input_units", None),
    }


def add_channels(provider, rows: list[dict], routing: str) -> None:
    for row in rows:
        provider.add_channel(
            defer_refresh=True,
            network=row["network"], station=row["station"],
            location=row["location"], channel=row["channel"],
            start_date=aware_utc(row["start_date"]), stop_date=aware_utc(row["end_date"]),
            sampling_rate_hz=row["sample_rate"], routing=routing,
            sensitivity=row["sensitivity"], input_units=row["input_units"],
        )
    provider.update_inventory()


def coverage_text(row: dict) -> str:
    """The channel's dates. One still running has no end, or one far in the future."""
    end = row["end_date"]
    running = end is None or aware_utc(end) > datetime.now(tz=timezone.utc)
    return f"{_day(row['start_date'])} → {'now' if running else _day(end)}"


def _day(value) -> str:
    return "?" if value is None else aware_utc(value).strftime("%Y-%m-%d")


def aware_utc(value) -> datetime:
    """None (no end date) means now."""
    if value is None:
        return datetime.now(tz=timezone.utc)
    moment = getattr(value, "datetime", value)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
