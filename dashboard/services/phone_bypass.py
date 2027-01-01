"""Emergency bypasses on managed phones.

When the box is down, a parent can turn OptiGate's filtering off on a
managed phone in its Parent options, with the parent code or the recovery
code. The app lifts the VPN's lockdown, narrows the tunnel to the box's
home address and sends DNS to a backup family filter. The bypass ends when
the box answers again, at a time the parent picked, when a parent ends it
on the phone, or when a parent asks here.

The phone keeps its own log and sends the newest few records in every
heartbeat. They are stored by start time, so each start and each end is
one Events entry and one ntfy alert, however many heartbeats were lost.
One that ended over a day before the box heard of it (a restored backup,
a phone long away) goes into Events only, and one older than the log is
left out: the phone keeps its own longer and sends it for ever (internal #819).
"""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import db
import system_events
from ntfy_sender import NtfySender
from services.device_alerts import DeviceAlerts
from services.device_label import DeviceLabel
from services.phone_wake import PHONE_WAKE
from services.result import Notice, ServiceError
from services.phone_clock import PhoneClock

EVENT_SOURCE = "managed-bypass"

# The last few that ended, on the device page.
RECENT_SHOWN = 5

# A log, kept a year.
KEEP = timedelta(days=365)

# Heard later than this after its end, a bypass is history: Events only.
_NEWS_FOR = timedelta(days=1)

CODES = {"parent_code": "parent code", "recovery_code": "recovery code"}

ENDINGS = {
    "box_back": "OptiGate was back",
    "time_up": "the time ran out",
    "phone": "a parent ended it on the phone",
    "dashboard": "a parent ended it from the dashboard",
    "removed": "management was removed",
    # The box's own: a newer start arrived while it still looked on.
    "superseded": "a newer one started",
}

# The phone's whole log (core/BypassHistory.kt KEPT); it sends its newest
# five, and a later app sending more is still heard.
MAX_ACCEPTED = 20

# Events' severities: filtering off stands out, its end is a recovery, one
# first heard after it ended is history.
STARTED, ENDED, USED = "error", "recovery", "info"

_MS_PER_SECOND = 1000


@dataclass(frozen=True)
class BypassRecord:
    """One bypass as the phone reports it, its times on the phone's clock."""

    started_ms: int
    until_ms: int | None
    code: str
    ended_ms: int | None
    ending: str | None

    def __post_init__(self) -> None:
        if self.started_ms <= 0:
            raise ValueError("A bypass starts at a positive time")
        if self.until_ms is not None and self.until_ms <= self.started_ms:
            raise ValueError("A bypass ends after it starts")
        if self.code not in CODES:
            raise ValueError(f"code must be one of: {', '.join(CODES)}")
        if (self.ended_ms is None) != (self.ending is None):
            raise ValueError("An end time comes with how it ended")
        if self.ending is not None and self.ending not in ENDINGS:
            raise ValueError(f"ending must be one of: {', '.join(ENDINGS)}")
        if self.ended_ms is not None and self.ended_ms < self.started_ms:
            raise ValueError("A bypass ends after it starts")

    def active(self) -> bool:
        return self.ended_ms is None

    def ended_before(self, age: timedelta) -> bool:
        """Whether it ended longer ago than `age`."""
        return self.ended_ms is not None and self.ended_ms < (time.time() - age.total_seconds()) * _MS_PER_SECOND


@dataclass(frozen=True)
class _News:
    """What the parents are told of a bypass: always in Events, and pushed while it is news."""

    severity: str
    message: str
    pushed: bool = True


class BypassAlerts:
    """The parents' ntfy alert for a bypass starting or ending; it opens the phone's page."""

    def __init__(self, sender_for: Callable[[sqlite3.Connection], NtfySender] | None = None,
                 dashboard_url: str | None = None) -> None:
        self._alerts = DeviceAlerts(EVENT_SOURCE, sender_for, dashboard_url)

    def send(self, conn: sqlite3.Connection, device_id: int, message: str) -> bool:
        """Whether it was delivered; a box without pushes sends nothing and logs nothing more."""
        if not self._alerts.ready(conn):
            return False
        return self._alerts.send(conn, device_id, f"OptiGate: {message}")


class PhoneBypass:
    """What phones report about their bypasses, and a parent ending one from the dashboard."""

    def __init__(self, conn: sqlite3.Connection, alerts: BypassAlerts | None = None) -> None:
        self._conn = conn
        self._alerts = alerts or BypassAlerts()
        self._clock = PhoneClock(conn)

    # -- the phone ---------------------------------------------------------

    def report(self, managed_id: int, device_id: int, records: list[BypassRecord]) -> None:
        """New starts and new ends are logged once each, and pushed while they are news."""
        told: list[_News] = []
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM managed_bypasses WHERE heard_at < ?",
                               (db.iso_secs_ago(KEEP.total_seconds()),))
            for record in records:
                if record.ended_before(KEEP):
                    continue
                news = self._store(managed_id, device_id, record)
                if news is not None:
                    told.append(news)

        for news in told:
            system_events.log_event(self._conn, EVENT_SOURCE, news.severity, news.message)
            if news.pushed:
                self._alerts.send(self._conn, device_id, news.message)

    def _store(self, managed_id: int, device_id: int, record: BypassRecord) -> _News | None:
        """What to tell the parents about this record, or None when they know."""
        row = self._conn.execute(
            "SELECT id, ended_ms FROM managed_bypasses WHERE managed_device_id = ? AND started_ms = ?",
            (managed_id, record.started_ms),
        ).fetchone()

        if row is None:
            if record.active():
                self._conn.execute(
                    "UPDATE managed_bypasses SET ended_ms = ?, ending = 'superseded' "
                    "WHERE managed_device_id = ? AND ended_ms IS NULL AND started_ms < ?",
                    (record.started_ms, managed_id, record.started_ms),
                )
            self._conn.execute(
                "INSERT INTO managed_bypasses (managed_device_id, started_ms, until_ms, code, ended_ms, ending, "
                "heard_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (managed_id, record.started_ms, record.until_ms, record.code, record.ended_ms, record.ending,
                 db.now_iso()),
            )
            if record.active():
                return _News(STARTED, self._started(device_id, record))
            return _News(USED, self._used(device_id, record), pushed=not record.ended_before(_NEWS_FOR))

        if row["ended_ms"] is None and not record.active():
            self._conn.execute(
                "UPDATE managed_bypasses SET ended_ms = ?, ending = ?, heard_at = ? WHERE id = ?",
                (record.ended_ms, record.ending, db.now_iso(), row["id"]),
            )
            return _News(ENDED, self._ended(device_id, record))

        return None

    def _started(self, device_id: int, record: BypassRecord) -> str:
        until = ("until OptiGate is back" if record.until_ms is None
                 else f"until {self._clock.moment(record.until_ms)}")
        return (f"A parent turned off OptiGate's filtering on {self._label(device_id)} at "
                f"{self._clock.moment(record.started_ms)} with the {CODES[record.code]}, {until}. Only the backup "
                f"filter blocks sites meanwhile.")

    def _used(self, device_id: int, record: BypassRecord) -> str:
        start = self._clock.moment(record.started_ms)
        end = self._clock.moment(record.ended_ms or record.started_ms)

        return (f"A parent turned off OptiGate's filtering on {self._label(device_id)} from {start} to {end} "
                f"with the {CODES[record.code]}. It ended because {ENDINGS[record.ending or 'removed']}.")

    def _ended(self, device_id: int, record: BypassRecord) -> str:
        return (f"OptiGate's filtering is back on on {self._label(device_id)} since "
                f"{self._clock.moment(record.ended_ms or record.started_ms)}: {ENDINGS[record.ending or 'removed']}.")

    def phone_enrolled_again(self, managed_id: int, enrolled_ms: int) -> None:
        """A bypass still on went with the app that reported it, which never says how it ended. Inside the caller's
        transaction."""
        self._conn.execute(
            "UPDATE managed_bypasses SET ended_ms = MAX(started_ms, ?), ending = 'removed', heard_at = ? "
            "WHERE managed_device_id = ? AND ended_ms IS NULL",
            (enrolled_ms, db.now_iso(), managed_id),
        )

    def policy(self, managed_id: int) -> dict:
        """Whether a parent asked here to end the bypass that is on."""
        return {"bypass_end": self.wanted(managed_id) > 0}

    def wanted(self, managed_id: int) -> int:
        """When a parent asked to end the bypass that is on, in milliseconds, or 0: what the held connection compares."""
        row = self._active(managed_id)
        return (row["restore_requested_ms"] or 0) if row else 0

    # -- the dashboard -----------------------------------------------------

    def restore(self, device_id: int) -> Notice:
        """A parent ends the bypass from the device page; the phone does it at its next check-in."""
        managed = self._managed(device_id)
        row = self._active(managed)
        if row is None:
            raise ServiceError("managed.bypass.none", "No emergency bypass is on on this phone.", status=409)

        if row["restore_requested_ms"] is None:
            with db.transaction(self._conn):
                self._conn.execute("UPDATE managed_bypasses SET restore_requested_ms = ? WHERE id = ?",
                                   (int(time.time() * _MS_PER_SECOND), row["id"]))
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"A parent asked to turn OptiGate's filtering back on on {self._label(device_id)}.")
        PHONE_WAKE.call(managed)

        return Notice("managed.bypass.restore_requested",
                      "The phone turns OptiGate's filtering back on at its next check-in, within seconds while "
                      "it is on.")

    def status(self, device_id: int) -> dict:
        """For the device page: the bypass that is on, if any, and the last few that ended."""
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        if row is None:
            return {"active": None, "recent": []}

        active = self._active(row["id"])
        ended = self._conn.execute(
            "SELECT started_ms, until_ms, code, ended_ms, ending FROM managed_bypasses "
            "WHERE managed_device_id = ? AND ended_ms IS NOT NULL ORDER BY started_ms DESC LIMIT ?",
            (row["id"], RECENT_SHOWN),
        ).fetchall()

        return {
            "active": None if active is None else {
                "since": PhoneClock.iso(active["started_ms"]),
                "until": PhoneClock.iso(active["until_ms"]),
                "code": active["code"],
                "restore_requested": active["restore_requested_ms"] is not None,
            },
            "recent": [{
                "since": PhoneClock.iso(item["started_ms"]),
                "until": PhoneClock.iso(item["until_ms"]),
                "ended": PhoneClock.iso(item["ended_ms"]),
                "code": item["code"],
                "ending": item["ending"],
            } for item in ended],
        }

    def _active(self, managed_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT id, started_ms, until_ms, code, restore_requested_ms FROM managed_bypasses "
            "WHERE managed_device_id = ? AND ended_ms IS NULL ORDER BY started_ms DESC LIMIT 1",
            (managed_id,),
        ).fetchone()

    def _managed(self, device_id: int) -> int:
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        if row is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)
        return row["id"]

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)
