#!/usr/bin/env python3
"""Tells the parents when a managed phone stops checking in while its
tunnel stays connected.

A phone the OptiGate app manages checks in every 5 minutes, asleep or not,
and that check-in is how a parent's changes reach it. On 2026-12-21 a
tablet that restarted itself at 2 AM kept its tunnel and held connection
but sent no check-in for 7 hours (an app bug, fixed since), and nothing
said so: its tunnel read as Connected.

So a phone whose tunnel has been Connected for STOPPED_AFTER and whose
last check-in reached the box more than STOPPED_AFTER ago raises this
alert (a phone back from a long time out of reach connects its tunnel a
few seconds before its first check-in, which is no reason to alert): one push that names no
device (ntfy's server reads it), an Events entry that names it, and the
banner on every dashboard page (`/meta`'s `checkins_stopped`). The next
check-in clears it, with a "checking in again" push and an Events entry.
A tunnel that isn't Connected is tunnel_status's own alert, so this one
starts only while the tunnel is up, and one raised ends without a push
when the tunnel goes down: tunnel_status alerts for that instead.

The banner and Events entry don't wait on ntfy: a push that fails is
logged by ParentAlert and not sent again.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable

import db
import system_events

# Six missed check-ins (owner, 2026-12-21).
STOPPED_AFTER = timedelta(minutes=30)

STOPPED = "OptiGate: a managed phone stopped checking in."
BACK = "OptiGate: a managed phone is checking in again."
EVENT_SOURCE = "managed-checkins"

SECONDS_PER_MINUTE = 60
# db.now_iso()'s form, which heartbeat_at is written in.
ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class ManagedCheckins:
    """Policy and writer for `managed_devices.checkins_alerted_at`."""

    def __init__(self, send: Callable[[sqlite3.Connection, str], bool]) -> None:
        """`send` delivers one message and says whether it was delivered."""
        self._send = send

    def sync(self, conn: sqlite3.Connection, now: datetime, connected_since: dict[int, str]) -> None:
        """`connected_since`: when each device whose tunnel is Connected now
        became Connected. Box times share db.now_iso()'s form, so they
        compare as strings."""
        rows = conn.execute(
            "SELECT m.id, m.device_id, m.heartbeat_at, m.checkins_alerted_at, "
            "COALESCE(d.label, d.mac_address) AS label "
            "FROM managed_devices m JOIN devices d ON d.id = m.device_id "
            "WHERE m.heartbeat_at IS NOT NULL AND m.removal_requested_at IS NULL"
        ).fetchall()
        cutoff = self._stamp(now - STOPPED_AFTER)

        stopped = [row for row in rows
                   if row["checkins_alerted_at"] is None and row["heartbeat_at"] < cutoff
                   and connected_since.get(row["device_id"], cutoff) < cutoff]
        alerted = [row for row in rows if row["checkins_alerted_at"] is not None]
        back = [row for row in alerted if row["heartbeat_at"] >= cutoff]
        dropped = [row for row in alerted if row["heartbeat_at"] < cutoff and row["device_id"] not in connected_since]

        if stopped:
            self._raise(conn, stopped, now)
        if back:
            self._clear(conn, back)
        if dropped:
            self._hand_over(conn, dropped)

    def _raise(self, conn: sqlite3.Connection, rows: list, now: datetime) -> None:
        with db.transaction(conn):
            conn.executemany("UPDATE managed_devices SET checkins_alerted_at = ? WHERE id = ?",
                             [(self._stamp(now), row["id"]) for row in rows])

        for row in rows:
            minutes = self._minutes_since(row["heartbeat_at"], now)
            system_events.log_event(
                conn, EVENT_SOURCE, "error",
                f"{row['label']} hasn't checked in for {minutes} minutes, though its VPN is connected: "
                "changes from the dashboard won't reach it until it checks in again.",
            )

        self._send(conn, STOPPED)

    def _clear(self, conn: sqlite3.Connection, rows: list) -> None:
        self._reset(conn, rows)

        for row in rows:
            system_events.log_event(conn, EVENT_SOURCE, "recovery", f"{row['label']} is checking in again.")

        self._send(conn, BACK)

    def _hand_over(self, conn: sqlite3.Connection, rows: list) -> None:
        """The tunnel went down too: its own alert takes over, without a push from here."""
        self._reset(conn, rows)

        for row in rows:
            system_events.log_event(conn, EVENT_SOURCE, "info",
                                    f"{row['label']}'s VPN is no longer connected either; its VPN status takes over.")

    @staticmethod
    def _reset(conn: sqlite3.Connection, rows: list) -> None:
        with db.transaction(conn):
            conn.executemany("UPDATE managed_devices SET checkins_alerted_at = NULL WHERE id = ?",
                             [(row["id"],) for row in rows])

    @staticmethod
    def _minutes_since(stamp: str, now: datetime) -> int:
        then = datetime.strptime(stamp, ISO_FORMAT).replace(tzinfo=timezone.utc)
        return int((now - then).total_seconds() // SECONDS_PER_MINUTE)

    @staticmethod
    def _stamp(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime(ISO_FORMAT)
