"""Single-app mode on managed phones (internal #716).

The phone's owner pins their phone to one app before handing it to a
younger child, in the OptiGate app. It isn't a parent control: no parent
turns it on. It ends with the owner's PIN or fingerprint, a parent's
code on the phone, a restart, the app being paused, or a parent's End
on the device page.

The phone sends the one on, or the last that ended, in every heartbeat.
They are stored by start time, so each start and each end is one Events
entry however many heartbeats were lost. No ntfy alert: it is the
child's own choice, and the device page shows it.
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from datetime import timedelta

import db
import system_events
from services.device_label import DeviceLabel
from services.phone_clock import PhoneClock
from services.phone_wake import PHONE_WAKE
from services.result import Notice, ServiceError

EVENT_SOURCE = "managed-single-app"

# A log, kept a year like the bypasses.
KEEP = timedelta(days=365)

ENDINGS = {
    "phone": "the phone's owner ended it",
    "parent": "a parent ended it on the phone",
    "dashboard": "a parent ended it from the dashboard",
    "paused": "the app was paused",
    "stopped": "the phone restarted",
    "removed": "management was removed",
    # The box's own: a newer start arrived while it still looked on.
    "superseded": "a newer one started",
}

SUPERSEDED = "superseded"

# What a phone may send: every ending but the box's own.
REPORTED_ENDINGS = tuple(ending for ending in ENDINGS if ending != SUPERSEDED)

# Android's limit on a package name.
MAX_PACKAGE = 255

_MS_PER_SECOND = 1000


@dataclass(frozen=True)
class SingleAppRecord:
    """Single-app mode as the phone reports it, its times on the phone's clock."""

    package: str
    started_ms: int
    ended_ms: int | None
    ending: str | None

    def __post_init__(self) -> None:
        if not self.package or len(self.package) > MAX_PACKAGE:
            raise ValueError("A single-app mode names its app")
        if self.started_ms <= 0:
            raise ValueError("A single-app mode starts at a positive time")
        if (self.ended_ms is None) != (self.ending is None):
            raise ValueError("An end time comes with how it ended")
        if self.ending is not None and self.ending not in ENDINGS:
            raise ValueError(f"ending must be one of: {', '.join(ENDINGS)}")
        if self.ended_ms is not None and self.ended_ms < self.started_ms:
            raise ValueError("A single-app mode ends after it starts")

    def active(self) -> bool:
        return self.ended_ms is None


class PhoneSingleApp:
    """What phones report about single-app mode, and a parent ending it from the dashboard."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._clock = PhoneClock(conn)

    # -- the phone ---------------------------------------------------------

    def report(self, managed_id: int, device_id: int, record: SingleAppRecord | None) -> None:
        """A new start and a new end are logged once each."""
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM managed_single_apps WHERE heard_at < ?",
                               (db.iso_secs_ago(KEEP.total_seconds()),))
            news = [] if record is None else self._store(managed_id, device_id, record)

        for message in news:
            system_events.log_event(self._conn, EVENT_SOURCE, "info", message)

    def _store(self, managed_id: int, device_id: int, record: SingleAppRecord) -> list[str]:
        """What to log about this record: nothing when it isn't news."""
        row = self._conn.execute(
            "SELECT id, ended_ms FROM managed_single_apps WHERE managed_device_id = ? AND started_ms = ?",
            (managed_id, record.started_ms),
        ).fetchone()

        if row is None:
            news = [self._ended(device_id, older) for older in self._supersede(managed_id, record.started_ms)]
            self._conn.execute(
                "INSERT INTO managed_single_apps (managed_device_id, package, started_ms, ended_ms, ending, heard_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (managed_id, record.package, record.started_ms, record.ended_ms, record.ending, db.now_iso()),
            )
            if record.active():
                return [*news, self._started(managed_id, device_id, record)]
            return [*news, self._used(managed_id, device_id, record)]

        if row["ended_ms"] is None and not record.active():
            self._conn.execute(
                "UPDATE managed_single_apps SET ended_ms = ?, ending = ?, heard_at = ? WHERE id = ?",
                (record.ended_ms, record.ending, db.now_iso(), row["id"]),
            )
            return [self._ended(device_id, record)]

        return []

    def _supersede(self, managed_id: int, started_ms: int) -> list[SingleAppRecord]:
        """Closes the ones still open that started before `started_ms`: the phone keeps only its newest."""
        rows = self._conn.execute(
            "SELECT id, package, started_ms FROM managed_single_apps "
            "WHERE managed_device_id = ? AND ended_ms IS NULL AND started_ms < ?",
            (managed_id, started_ms),
        ).fetchall()

        closed = []
        for row in rows:
            self._conn.execute(
                "UPDATE managed_single_apps SET ended_ms = ?, ending = ?, heard_at = ? WHERE id = ?",
                (started_ms, SUPERSEDED, db.now_iso(), row["id"]),
            )
            closed.append(SingleAppRecord(row["package"], row["started_ms"], started_ms, SUPERSEDED))

        return closed

    def _started(self, managed_id: int, device_id: int, record: SingleAppRecord) -> str:
        return (f"Single-app mode started on {self._label(device_id)} at {self._clock.moment(record.started_ms)}: "
                f"only {self._app(managed_id, record.package)} and calls work.")

    def _used(self, managed_id: int, device_id: int, record: SingleAppRecord) -> str:
        start = self._clock.moment(record.started_ms)
        end = self._clock.moment(record.ended_ms or record.started_ms)

        return (f"Single-app mode ran on {self._label(device_id)} with {self._app(managed_id, record.package)} "
                f"from {start} to {end}. It ended because {ENDINGS[record.ending or 'stopped']}.")

    def _ended(self, device_id: int, record: SingleAppRecord) -> str:
        return (f"Single-app mode ended on {self._label(device_id)} at "
                f"{self._clock.moment(record.ended_ms or record.started_ms)}: {ENDINGS[record.ending or 'stopped']}.")

    def phone_enrolled_again(self, managed_id: int, enrolled_ms: int) -> None:
        """A single-app mode still on went with the app that reported it, which never says how it ended. Inside the
        caller's transaction."""
        self._conn.execute(
            "UPDATE managed_single_apps SET ended_ms = MAX(started_ms, ?), ending = 'removed', heard_at = ? "
            "WHERE managed_device_id = ? AND ended_ms IS NULL",
            (enrolled_ms, db.now_iso(), managed_id),
        )

    def policy(self, managed_id: int) -> dict:
        """The start of the single-app mode a parent ended here, so an older ask never ends a newer one."""
        row = self._active(managed_id)
        wanted = row is not None and row["end_requested_ms"] is not None
        return {"single_app_end": row["started_ms"] if wanted else None}

    def wanted(self, managed_id: int) -> int:
        """When a parent asked to end the one that is on, in milliseconds, or 0: what the held connection compares."""
        row = self._active(managed_id)
        return (row["end_requested_ms"] or 0) if row else 0

    # -- the dashboard -----------------------------------------------------

    def end(self, device_id: int) -> Notice:
        """A parent ends it from the device page; the phone does it at its next check-in."""
        managed = self._managed(device_id)
        row = self._active(managed)
        if row is None:
            raise ServiceError("managed.single_app.none", "Single-app mode isn't on on this phone.", status=409)

        if row["end_requested_ms"] is None:
            with db.transaction(self._conn):
                self._conn.execute("UPDATE managed_single_apps SET end_requested_ms = ? WHERE id = ?",
                                   (int(time.time() * _MS_PER_SECOND), row["id"]))
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"A parent asked to end single-app mode on {self._label(device_id)}.")
        PHONE_WAKE.call(managed)

        return Notice("managed.single_app.end_requested",
                      "The phone ends single-app mode at its next check-in, within seconds while it is on, "
                      "and locks its screen.")

    def status(self, device_id: int) -> dict:
        """For the device page: the single-app mode that is on, if any."""
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        active = None if row is None else self._active(row["id"])
        if active is None:
            return {"active": None}

        return {"active": {
            "package": active["package"],
            "app": self._app(row["id"], active["package"]),
            "since": PhoneClock.iso(active["started_ms"]),
            "end_requested": active["end_requested_ms"] is not None,
        }}

    def _active(self, managed_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT id, package, started_ms, end_requested_ms FROM managed_single_apps "
            "WHERE managed_device_id = ? AND ended_ms IS NULL ORDER BY started_ms DESC LIMIT 1",
            (managed_id,),
        ).fetchone()

    def _managed(self, device_id: int) -> int:
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        if row is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)
        return row["id"]

    def _app(self, managed_id: int, package: str) -> str:
        """The app's name as the phone last reported it, or its package."""
        row = self._conn.execute(
            "SELECT label FROM managed_device_apps WHERE managed_device_id = ? AND package = ?",
            (managed_id, package),
        ).fetchone()
        return row["label"] if row else package

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)
