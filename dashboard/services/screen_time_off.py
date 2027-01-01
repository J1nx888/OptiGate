"""Bedtime and downtime off on a managed phone, set by a parent behind
the parent code on the phone itself (services/phone_overrides.py) and
ended early from the dashboard (internal #214). While it lasts the phone's full
lockouts and app-pausing schedules don't run for it on the box either
(schedule_eval.lifted_on_phone)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import db
import system_events
from services.result import Notice

# The same source as the phone's own changes, so both read together in Events.
EVENT_SOURCE = "managed-on-phone"


class ScreenTimeOff:
    """Bedtime and downtime off on a managed phone, set behind the parent
    code on the phone (managed_devices.screen_time_off_until)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, until: datetime) -> None:
        """A later end wins over an earlier one; one already past changes nothing.
        One statement, so it also works inside a caller's transaction."""
        value = until.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._conn.execute(
            "UPDATE managed_devices SET screen_time_off_until = ? WHERE device_id = ? AND ? > ? "
            "AND (screen_time_off_until IS NULL OR screen_time_off_until < ?)",
            (value, device_id, value, db.now_iso(), value),
        )

    def until(self, device_id: int) -> str | None:
        """Its end while it lasts, else None."""
        row = self._conn.execute(
            "SELECT screen_time_off_until FROM managed_devices WHERE device_id = ? AND screen_time_off_until > ?",
            (device_id, db.now_iso()),
        ).fetchone()
        return row[0] if row else None

    def for_person(self, user_id: int) -> list[dict]:
        """The person's phones where it lasts: their person page says so, since
        a schedule shown as on there doesn't run on those phones."""
        rows = self._conn.execute(
            "SELECT d.id, COALESCE(NULLIF(d.label, ''), d.mac_address) AS label, m.screen_time_off_until "
            "FROM managed_devices m JOIN devices d ON d.id = m.device_id "
            "WHERE d.user_id = ? AND m.screen_time_off_until > ? ORDER BY d.id",
            (user_id, db.now_iso()),
        )
        return [{"device_id": r["id"], "label": r["label"], "until": r["screen_time_off_until"]} for r in rows]

    def end(self, device_id: int) -> Notice:
        """A parent turns bedtime and downtime back on from the dashboard."""
        with db.transaction(self._conn):
            ended = self._conn.execute(
                "UPDATE managed_devices SET screen_time_off_until = NULL "
                "WHERE device_id = ? AND screen_time_off_until IS NOT NULL",
                (device_id,),
            ).rowcount
        if ended:
            label = self._conn.execute(
                "SELECT COALESCE(NULLIF(label, ''), mac_address) FROM devices WHERE id = ?", (device_id,),
            ).fetchone()[0]
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"A parent turned bedtime and downtime back on for {label} on the dashboard.")
        return Notice("managed.screen_time_back_on",
                      "Bedtime and downtime are back on. The phone follows at its next check-in.")
