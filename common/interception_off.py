#!/usr/bin/env python3
"""Interception turned off from the dashboard (internal #142), instead of
`docker compose stop controller arp-worker nftables-manager` over SSH.

The dashboard has no Docker access, so nothing is stopped: it stores one
setting, and the running interception services stand down while it is
set. The controller sends arp-worker an empty target list, which sends
every device's real MAC back to it and to the gateway (the same corrective
pass a device leaving interception gets), and publishes the flag in its
desired policy, where nftables-manager reads it and removes its table.
Turning interception back on clears the setting; nothing has to start.

A timed off ends by itself: read() stops reporting it once its end has
passed, and the controller clears the setting and logs the event.

The setting is JSON ({"at", "until", "by"}) in one row, so it is written
and cleared whole. One that can't be parsed raises ValueError: the
controller then keeps whatever it last applied rather than guessing.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db
import system_events

SETTING = "interception_off"
EVENT_SOURCE = "interception"

# How long an off lasts; None is until an admin turns it back on.
DURATIONS: dict[str, timedelta | None] = {
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "until_on": None,
}

_ISO = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class InterceptionOff:
    """`at` and `until` are UTC in db.now_iso()'s format; `until` is None
    for an off that lasts until an admin turns interception back on."""

    at: str
    until: str | None
    by: str

    def to_json(self) -> dict:
        return {"at": self.at, "until": self.until, "by": self.by}


def read(conn: sqlite3.Connection, now: datetime | None = None) -> InterceptionOff | None:
    """The off in effect, or None when interception is on (never turned
    off, turned back on, or a timed off that has ended). ValueError when
    the stored value can't be parsed."""
    stored = _stored(conn)
    if stored is None or _ended(stored, now):
        return None
    return stored


def turn_off(conn: sqlite3.Connection, duration: str, *, by: str, client_ip: str,
             now: datetime | None = None) -> InterceptionOff:
    """Stores the off and logs who turned interception off, from where and
    for how long. Turning it off again while it is off replaces the end."""
    if duration not in DURATIONS:
        raise ValueError(f"duration must be one of {list(DURATIONS)}, got {duration!r}")
    moment = _now(now)
    length = DURATIONS[duration]
    off = InterceptionOff(
        at=_iso(moment),
        until=_iso(moment + length) if length is not None else None,
        by=by,
    )
    db.set_setting(conn, SETTING, json.dumps(off.to_json(), sort_keys=True))
    ends = f"until {off.until}" if off.until else "until it is turned back on"
    system_events.log_event(conn, EVENT_SOURCE, "info",
                            f"Interception turned off by {by} from {client_ip}, {ends}.")
    return off


def turn_on(conn: sqlite3.Connection, *, by: str, client_ip: str) -> bool:
    """Clears the off. False when interception was already on (nothing is
    logged then). A value that can't be parsed is cleared too: turning
    interception back on is the way out of it."""
    try:
        if read(conn) is None:
            return False
    except ValueError:
        pass
    conn.execute("DELETE FROM settings WHERE key = ?", (SETTING,))
    system_events.log_event(conn, EVENT_SOURCE, "recovery",
                            f"Interception turned back on by {by} from {client_ip}.")
    return True


def end_if_due(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """Clears a timed off whose end has passed and logs that interception
    came back on. Only the exact value it read is cleared, so an admin
    turning interception off again at the same moment is never undone,
    and only one caller logs the end. Called by the controller each cycle;
    read() already treats an ended off as on, so this is tidying."""
    raw = db.get_setting(conn, SETTING, "")
    if not raw:
        return False
    stored = _parse(raw)
    if not _ended(stored, now):
        return False
    if conn.execute("DELETE FROM settings WHERE key = ? AND value = ?", (SETTING, raw)).rowcount != 1:
        return False
    system_events.log_event(conn, EVENT_SOURCE, "recovery",
                            f"Interception turned back on: the off {stored.by} set at {stored.at} ended.")
    conn.commit()
    return True


def _stored(conn: sqlite3.Connection) -> InterceptionOff | None:
    raw = db.get_setting(conn, SETTING, "")
    return _parse(raw) if raw else None


def _parse(raw: str) -> InterceptionOff:
    try:
        value = json.loads(raw)
        off = InterceptionOff(at=str(value["at"]), until=value.get("until"), by=str(value.get("by") or ""))
        datetime.strptime(off.at, _ISO)
        if off.until is not None:
            datetime.strptime(off.until, _ISO)
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f"unreadable {SETTING} setting: {raw!r}") from exc
    return off


def _ended(off: InterceptionOff, now: datetime | None) -> bool:
    return off.until is not None and off.until <= _iso(_now(now))


def _now(now: datetime | None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.strftime(_ISO)
