"""USB debugging on a managed phone for one hour (internal #549).

The release app keeps USB debugging off for good. A parent at home can
open it for an hour when a phone needs looking at; the phone hears the
end time at its next check-in, opens it, and locks it again on its own
alarm when the hour is up, whether or not it can reach the box. Every
change is an Events entry, and so is a phone that says debugging is
still open after the hour.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import db
import system_events
from services.device_label import DeviceLabel
from services.result import Notice, ServiceError
from services.timefmt import household_tz, moment_label

EVENT_SOURCE = "managed-debugging"

# Owner's choice: one hour, then the phone locks debugging again.
WINDOW = timedelta(minutes=60)
# A phone checks in about every 5 minutes: still open after this is wrong.
REPORT_GRACE = timedelta(minutes=10)

_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class PhoneDebugging:
    """A parent opening or closing a phone's USB debugging window, and what the phone says about it."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, on: bool) -> Notice:
        """On starts a fresh hour, also while one is open; off ends it now."""
        now = self._now()
        row = self._conn.execute(
            "SELECT id, debugging_until FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        if row is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        was_open = self._open(row["debugging_until"], now)
        if not on and not was_open:
            return Notice("managed.debugging.off", "USB debugging is off.")

        until = now + WINDOW if on else now
        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_devices SET debugging_until = ? WHERE id = ?", (self._iso(until), row["id"]),
            )

        label = self._label(device_id)
        if on:
            ends = moment_label(until.astimezone(household_tz(self._conn)), now)
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"A parent turned on USB debugging on {label} until {ends}.")
            return Notice("managed.debugging.on",
                          "USB debugging opens on the phone at its next check-in and locks again on its own "
                          "after an hour.")

        system_events.log_event(self._conn, EVENT_SOURCE, "info", f"A parent turned off USB debugging on {label}.")
        return Notice("managed.debugging.off",
                      "USB debugging is off. The phone locks it at its next check-in, or at the end of the hour "
                      "if it can't be reached.")

    def policy(self, managed_id: int) -> dict:
        """The end of an open window, in epoch milliseconds, or None: an absolute
        time, so a late check-in doesn't stretch the hour."""
        row = self._conn.execute(
            "SELECT debugging_until FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        until = self._parse(row["debugging_until"]) if row else None
        if until is None or until <= self._now():
            return {"debugging_until_ms": None}
        return {"debugging_until_ms": int(until.timestamp() * 1000)}

    def status(self, device_id: int) -> dict:
        """For the device page: the end of an open window, or None."""
        row = self._conn.execute(
            "SELECT debugging_until FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        value = row["debugging_until"] if row else None
        return {"until": value if self._open(value, self._now()) else None}

    def check_report(self, managed_id: int, device_id: int, debugging: bool | None) -> None:
        """Before the heartbeat is stored: a phone that says debugging is open with
        no window, or well after its window, is an Events warning, once, at the
        first such check-in."""
        if not debugging:
            return

        row = self._conn.execute(
            "SELECT debugging_until, heartbeat, heartbeat_at FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        if row is None:
            return

        until = self._parse(row["debugging_until"])
        overdue_at = until + REPORT_GRACE if until else None
        if overdue_at is not None and self._now() < overdue_at:
            return

        last_at = self._parse(row["heartbeat_at"])
        last_open = bool(row["heartbeat"]) and json.loads(row["heartbeat"]).get("debugging") is True
        last_overdue = overdue_at is None or (last_at is not None and last_at >= overdue_at)
        if last_open and last_overdue:
            return

        system_events.log_event(self._conn, EVENT_SOURCE, "error",
                                f"{self._label(device_id)} says USB debugging is open, but no window is.")

    def _open(self, value: str | None, now: datetime) -> bool:
        until = self._parse(value)
        return until is not None and until > now

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc).replace(microsecond=0)

    @staticmethod
    def _iso(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime(_ISO_FORMAT)

    @staticmethod
    def _parse(value: str | None) -> datetime | None:
        if not value:
            return None
        return datetime.strptime(value, _ISO_FORMAT).replace(tzinfo=timezone.utc)
