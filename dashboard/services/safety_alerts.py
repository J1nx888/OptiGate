"""The parents' alert that safety scanning on a phone can't fully work
(internal #534, the internal design notes 4.9).

While a parent has scanning on, a check-in that says `degraded` or
`no_permission` raises it at once: an Events entry, one push alert, and
a banner on every dashboard page. Acknowledging hides the banner for a
day; it comes back while the problem lasts. A check-in that says
scanning works again clears it, with an Events entry; turning scanning
off clears it quietly.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import db
import system_events
from ntfy_sender import NtfySender
from services.device_alerts import SAFETY_PART, DeviceAlerts
from services.device_label import DeviceLabel
from services.phone_safety import EVENT_SOURCE
from services.result import Notice, ServiceError

TROUBLE = ("degraded", "no_permission")
WORKING = ("scanning", "waiting")
HIDDEN_FOR = timedelta(days=1)

NO_ACCESS = "the app has no access to the phone's photos and videos"

# Why a `degraded` phone's scan is partial, in the phone's own words
# (services/phone_safety.py REASONS); the Events entry names each one.
REASON_PROBLEM = {
    "no_all_files": "all-files access was switched off on the phone, so hidden folders can't be checked",
    "model_failed": "a model failed its check, so photos wait for it",
    "no_texts": "the app can't read the phone's texts",
    "no_screen": "the screen reader for Google Messages is off, so RCS and sent texts there aren't checked",
    "no_notifications": "the notification reader for Google Messages is off",
}
UNNAMED_PROBLEM = "part of it can't run; the device page says why"


class SafetyPush:
    """The push alert, which opens the phone's device page."""

    def __init__(self, sender_for: Callable[[sqlite3.Connection], NtfySender] | None = None,
                 dashboard_url: str | None = None) -> None:
        self._alerts = DeviceAlerts(EVENT_SOURCE, sender_for, dashboard_url)

    def send(self, conn: sqlite3.Connection, device_id: int, label: str) -> bool:
        message = f"OptiGate: safety scanning on {label} isn't fully working. See the device page."
        return self._alerts.send(conn, device_id, message, SAFETY_PART)


class SafetyAlerts:
    """Raises, clears and lists the alert, per managed phone."""

    def __init__(self, conn: sqlite3.Connection, push: SafetyPush | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self._conn = conn
        self._push = push or SafetyPush()
        self._now = now or (lambda: datetime.now(timezone.utc))

    def report(self, managed_id: int, device_id: int, state: str | None, reasons: tuple[str, ...] = ()) -> None:
        """What a check-in said, and why it is degraded; None (an app from before scanning) changes nothing."""
        if state is None:
            return

        row = self._conn.execute(
            "SELECT safety_scan, safety_alerted_at FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        raised = row["safety_alerted_at"] is not None

        if row["safety_scan"] and state in TROUBLE:
            if not raised:
                self._raise(managed_id, device_id, state, reasons)
        elif raised:
            self.clear(managed_id)
            if state in WORKING:
                system_events.log_event(self._conn, EVENT_SOURCE, "recovery",
                                        f"Safety scanning on {self._label(device_id)} works again.")

    def clear(self, managed_id: int) -> None:
        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_devices SET safety_alerted_at = NULL, safety_acknowledged_at = NULL WHERE id = ?",
                (managed_id,),
            )

    def acknowledge(self, device_id: int) -> Notice:
        with db.transaction(self._conn):
            changed = self._conn.execute(
                "UPDATE managed_devices SET safety_acknowledged_at = ? "
                "WHERE device_id = ? AND safety_alerted_at IS NOT NULL",
                (self._iso(self._now()), device_id),
            ).rowcount
        if not changed:
            raise ServiceError("managed.safety.no_alert", "Safety scanning on this phone has no alert open.",
                               status=404)

        return Notice("managed.safety.acknowledged",
                      "Acknowledged. The banner comes back in a day if scanning still isn't fully working.")

    def open(self) -> list[dict]:
        """For every page's banner: [{device_id, label, state, reasons}], acknowledged ones left out for a day."""
        shown_before = self._iso(self._now() - HIDDEN_FOR)
        rows = self._conn.execute(
            "SELECT device_id, heartbeat FROM managed_devices "
            "WHERE safety_scan AND safety_alerted_at IS NOT NULL "
            "AND (safety_acknowledged_at IS NULL OR safety_acknowledged_at <= ?)",
            (shown_before,),
        ).fetchall()

        alerts = []
        for row in rows:
            heartbeat = json.loads(row["heartbeat"] or "{}")
            alerts.append({
                "device_id": row["device_id"], "label": self._label(row["device_id"]),
                "state": heartbeat.get("safety_state"), "reasons": heartbeat.get("safety_reasons") or [],
            })
        return sorted(alerts, key=lambda alert: alert["label"].casefold())

    def _raise(self, managed_id: int, device_id: int, state: str, reasons: tuple[str, ...]) -> None:
        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_devices SET safety_alerted_at = ?, safety_acknowledged_at = NULL WHERE id = ?",
                (self._iso(self._now()), managed_id),
            )

        label = self._label(device_id)
        system_events.log_event(self._conn, EVENT_SOURCE, "error",
                                f"Safety scanning on {label} isn't fully working: {self._problem(state, reasons)}.")
        self._push.send(self._conn, device_id, label)

    @staticmethod
    def _problem(state: str, reasons: tuple[str, ...]) -> str:
        if state == "no_permission":
            return NO_ACCESS

        named = [problem for reason, problem in REASON_PROBLEM.items() if reason in reasons]
        return "; ".join(named) if named else UNNAMED_PROBLEM

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)

    @staticmethod
    def _iso(moment: datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
