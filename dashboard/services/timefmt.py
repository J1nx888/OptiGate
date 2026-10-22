"""UTC timestamp parsing shared by the legacy `local_ts` filter and the
API serializers (internal #30: every stored timestamp is UTC)."""
from __future__ import annotations

import zoneinfo
from datetime import datetime, timezone

import db


def parse_utc_ts(ts) -> datetime | None:
    """A stored UTC timestamp (`2026-09-11T00:42:00Z` from db.now_iso(), or
    the space-separated `datetime('now')` form) as an aware datetime, or
    None if it isn't one. (Was dashboard._parse_utc_ts.)"""
    s = str(ts).strip().replace("T", " ").replace("Z", "")
    try:
        return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def iso_utc(ts) -> str | None:
    """Normalises any stored timestamp to `YYYY-MM-DDTHH:MM:SSZ` for the
    API. None/empty -> None; an unparseable value is passed through as-is
    (never hidden), same policy as the legacy filter."""
    if not ts:
        return None
    dt = parse_utc_ts(ts)
    if dt is None:
        return str(ts)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_utc_dt(value: datetime) -> str:
    """An aware datetime as `YYYY-MM-DDTHH:MM:SSZ`."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def household_tz_name(conn) -> str:
    return (db.get_setting(conn, "household_time_zone", "UTC") or "UTC").strip()


def household_tz(conn):
    """The dashboard's configured display timezone (`household_time_zone`
    setting, same one the Settings page and schedules use). Falls back to
    UTC for an unset or unrecognised value. (Was dashboard._household_tz.)"""
    try:
        return zoneinfo.ZoneInfo(household_tz_name(conn))
    except Exception:
        return zoneinfo.ZoneInfo("UTC")
