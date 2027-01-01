"""Pausing or locking a managed phone on demand (internal #449, #448): one
feature with two levels. Paused, only the apps bedtime leaves (calls,
texts, the clock and the person's bedtime apps) work; locked, only
calls. It lasts until a parent ends it, and reaches the phone with its
next check-in, in the heartbeat's policy. Live state, never in a backup.
"""
from __future__ import annotations

import sqlite3

import db
import system_events
from services.result import Notice, ServiceError

PAUSE = "pause"
LOCK = "lock"
LEVELS = (PAUSE, LOCK)

EVENT_SOURCE = "managed-hold"

_DONE = {
    PAUSE: Notice("managed.hold.paused",
                  "Paused. The phone pauses its apps the next time it checks in, within a few minutes while it is on."),
    LOCK: Notice("managed.hold.locked",
                 "Locked. The phone allows only calls from its next check-in, within a few minutes while it is on."),
    None: Notice("managed.hold.ended", "Ended. The phone's apps come back the next time it checks in."),
}

_EVENT = {
    PAUSE: "A parent paused {label}.",
    LOCK: "A parent locked {label}: calls only.",
    None: "A parent ended the pause or lock on {label}.",
}


class PhoneHold:
    """Sets the managed_devices row's hold and when it began; ManagedDevices.view shows it."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, level: str | None) -> Notice:
        """`level` pause, lock, or None to end it."""
        if level not in (*LEVELS, None):
            raise ServiceError("managed.hold.bad_level", "Choose pause, lock or neither.", field="hold")

        with db.transaction(self._conn):
            changed = self._conn.execute(
                "UPDATE managed_devices SET hold = ?, "
                "hold_at = CASE WHEN ? IS NULL THEN NULL WHEN hold IS ? THEN hold_at ELSE ? END "
                "WHERE device_id = ?",
                (level, level, level, db.now_iso(), device_id),
            ).rowcount
        if not changed:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        label = self._conn.execute(
            "SELECT COALESCE(NULLIF(label, ''), mac_address) FROM devices WHERE id = ?", (device_id,),
        ).fetchone()[0]
        system_events.log_event(self._conn, EVENT_SOURCE, "info", _EVENT[level].format(label=label))

        return _DONE[level]
