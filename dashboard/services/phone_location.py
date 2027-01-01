"""Where a managed phone is (internal #532, the internal design notes).

A parent turns sharing on per phone, at home. The phone then sends a
fresh position with each check-in, through its tunnel, signed like every
other request; the box keeps 14 days of them and nothing leaves it. While
sharing is on, Location is locked on unless a parent lets the child turn
it off. An admin opens the position deliberately, and every opening is an
Events entry; the device page shows only whether sharing is on and what
the phone said about it. Locate now asks the phone for a fresh position
through its held connection (services/phone_wake.py).
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import db
import system_events
from services.device_label import DeviceLabel
from services.phone_wake import PHONE_WAKE
from services.result import Notice, ServiceError

EVENT_SOURCE = "managed-location"

# Nothing older is kept (owner's choice, internal #532).
RETENTION_DAYS = 14
_DAY_SECONDS = 24 * 60 * 60

# Degrees times 10^7, the whole-number form the phone sends.
E7 = 10_000_000
MAX_LATITUDE_E7 = 90 * E7
MAX_LONGITUDE_E7 = 180 * E7
# A position less precise than this says nothing useful.
MAX_ACCURACY_M = 100_000
MAX_PROVIDER = 16

# What the phone says about its location while sharing is on.
STATES = ("sharing", "waiting", "location_off", "no_permission")

# A Locate now the phone hasn't answered by then is dropped: it was offline.
LOCATE_EXPIRY_MS = 10 * 60 * 1000

_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Fix:
    """One position as the phone took it."""

    latitude_e7: int
    longitude_e7: int
    accuracy_m: int
    fixed_ms: int
    provider: str

    def fixed_at(self) -> str:
        return datetime.fromtimestamp(self.fixed_ms / 1000, tz=timezone.utc).strftime(_ISO_FORMAT)


class PhoneLocation:
    """Sharing on or off, the positions phones send, and an admin's look at the latest."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, sharing: bool, unlocked: bool) -> Notice:
        """Turning sharing off deletes the phone's positions."""
        with db.transaction(self._conn):
            row = self._conn.execute(
                "SELECT id, location_sharing, location_unlocked FROM managed_devices WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if row is None:
                raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

            unlocked = unlocked and sharing
            self._conn.execute(
                "UPDATE managed_devices SET location_sharing = ?, location_unlocked = ? WHERE id = ?",
                (int(sharing), int(unlocked), row["id"]),
            )
            if not sharing:
                self._conn.execute("DELETE FROM managed_locations WHERE managed_device_id = ?", (row["id"],))
                self._conn.execute("UPDATE managed_devices SET locate_requested_ms = NULL WHERE id = ?", (row["id"],))

        if (bool(row["location_sharing"]), bool(row["location_unlocked"])) != (sharing, unlocked):
            system_events.log_event(self._conn, EVENT_SOURCE, "info", self._change(device_id, sharing, unlocked))

        if not sharing:
            return Notice("managed.location.off",
                          "Location sharing is off. The phone stops at its next check-in, and its saved "
                          "positions are deleted.")
        return Notice("managed.location.on",
                      "Location sharing is on. The phone starts at its next check-in, within a few minutes "
                      "while it is on.")

    def _change(self, device_id: int, sharing: bool, unlocked: bool) -> str:
        label = self._label(device_id)
        if not sharing:
            return f"A parent turned off location sharing for {label}. Its saved positions were deleted."
        if unlocked:
            return f"A parent turned on location sharing for {label}. The child can turn Location off."
        return f"A parent turned on location sharing for {label}, with Location locked on."

    def policy(self, managed_id: int) -> dict:
        """What the phone applies: share its location, whether Location
        stays locked on, and the Locate now waiting for an answer, if any."""
        row = self._conn.execute(
            "SELECT location_sharing, location_unlocked, locate_requested_ms FROM managed_devices WHERE id = ?",
            (managed_id,),
        ).fetchone()
        sharing = bool(row and row["location_sharing"])
        return {
            "location": sharing,
            "location_lock": sharing and not row["location_unlocked"],
            "locate": self._waiting(row["locate_requested_ms"]) if sharing else None,
        }

    def locate(self, device_id: int) -> Notice:
        """Locate now: the phone takes a fresh position and checks in with
        it. A request already waiting is kept, so tapping again changes nothing."""
        with db.transaction(self._conn):
            row = self._conn.execute(
                "SELECT id, location_sharing, locate_requested_ms FROM managed_devices WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if row is None:
                raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)
            if not row["location_sharing"]:
                raise ServiceError("managed.location.not_sharing", "Location sharing is off for this phone.",
                                   status=409)

            if self._waiting(row["locate_requested_ms"]) is None:
                self._conn.execute(
                    "UPDATE managed_devices SET locate_requested_ms = ? WHERE id = ?", (self._now_ms(), row["id"]),
                )

        PHONE_WAKE.call(row["id"])
        return Notice("managed.location.locating", "Asking the phone where it is now.")

    def wanted(self, managed_id: int) -> int:
        """The Locate now waiting for this phone, or 0: what its held connection compares."""
        row = self._conn.execute(
            "SELECT location_sharing, locate_requested_ms FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        if row is None or not row["location_sharing"]:
            return 0
        return self._waiting(row["locate_requested_ms"]) or 0

    def answered(self, managed_id: int, request_ms: int) -> None:
        """The phone checked in with its answer to the Locate now made at `request_ms`."""
        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_devices SET locate_requested_ms = NULL WHERE id = ? AND locate_requested_ms = ?",
                (managed_id, request_ms),
            )

    def _waiting(self, request_ms: int | None) -> int | None:
        if request_ms is None or self._now_ms() - request_ms > LOCATE_EXPIRY_MS:
            return None
        return request_ms

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def record(self, managed_id: int, fix: Fix) -> None:
        """A position from a check-in; ignored while sharing is off (a
        check-in sent before the phone heard), or when it is the same fix
        again. Old positions of every phone go at the same time."""
        with db.transaction(self._conn):
            sharing = self._conn.execute(
                "SELECT location_sharing FROM managed_devices WHERE id = ?", (managed_id,),
            ).fetchone()
            if sharing and sharing["location_sharing"]:
                fixed_at = fix.fixed_at()
                known = self._conn.execute(
                    "SELECT 1 FROM managed_locations WHERE managed_device_id = ? AND fixed_at = ?",
                    (managed_id, fixed_at),
                ).fetchone()
                if known is None:
                    self._conn.execute(
                        "INSERT INTO managed_locations (managed_device_id, latitude_e7, longitude_e7, accuracy_m, "
                        "fixed_at, received_at, provider) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (managed_id, fix.latitude_e7, fix.longitude_e7, fix.accuracy_m, fixed_at, db.now_iso(),
                         fix.provider),
                    )
            self._prune()

    def _prune(self) -> None:
        self._conn.execute(
            "DELETE FROM managed_locations WHERE received_at < ?", (db.iso_secs_ago(RETENTION_DAYS * _DAY_SECONDS),),
        )

    def sharing(self, device_id: int) -> dict | None:
        """For the device page: no position, only whether sharing is on."""
        row = self._conn.execute(
            "SELECT location_sharing, location_unlocked, locate_requested_ms FROM managed_devices WHERE device_id = ?",
            (device_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "sharing": bool(row["location_sharing"]),
            "unlocked": bool(row["location_unlocked"]),
            "locating": bool(row["location_sharing"]) and self._waiting(row["locate_requested_ms"]) is not None,
        }

    def latest(self, device_id: int) -> dict:
        """The last position, for an admin who asked to see it; Events records each look."""
        row = self._conn.execute(
            "SELECT id, location_sharing FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        if row is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)
        if not row["location_sharing"]:
            raise ServiceError("managed.location.not_sharing", "Location sharing is off for this phone.", status=409)

        with db.transaction(self._conn):
            self._prune()
        last = self._conn.execute(
            "SELECT latitude_e7, longitude_e7, accuracy_m, fixed_at, received_at, provider FROM managed_locations "
            "WHERE managed_device_id = ? ORDER BY fixed_at DESC LIMIT 1",
            (row["id"],),
        ).fetchone()

        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"An admin looked at where {self._label(device_id)} is.")

        if last is None:
            return {"position": None}
        return {"position": {
            "latitude": last["latitude_e7"] / E7,
            "longitude": last["longitude_e7"] / E7,
            "accuracy_m": last["accuracy_m"],
            "fixed_at": last["fixed_at"],
            "received_at": last["received_at"],
            "provider": last["provider"],
        }}

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)
