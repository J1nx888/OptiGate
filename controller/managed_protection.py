#!/usr/bin/env python3
"""Tells the parents when a managed phone reports its protection off
(internal #214 Phase 2, the internal design notes, "Heartbeat").

The OptiGate app is the phone's device owner, so Android itself keeps the
VPN always on with lockdown. A heartbeat saying either is off means the
protection was changed, not that the phone is asleep: the alert goes at
once. It stays open until a heartbeat says both are on again, which sends
a "back" alert. A parent's emergency bypass (dashboard/services/
phone_bypass.py) lifts lockdown on purpose and alerts on its own, so
neither alert changes while a heartbeat names one. A phone that stops sending heartbeats is tunnel_status's
Not seen, as in Phase 1.

Like tunnel_status's alerts, the messages name no device: tapping one
opens Integrations > Away from home.
"""
from __future__ import annotations

import sqlite3
from typing import Callable

import db
from phone_protection import OFF, ON, protection

PROTECTION_CHANGED = "OptiGate: protection was changed on a managed phone."
PROTECTION_BACK = "OptiGate: a managed phone is protected again."


class ManagedProtection:
    """Policy and writer for `managed_devices.protection_alerted_at`."""

    def __init__(self, send: Callable[[sqlite3.Connection, str], bool]) -> None:
        """`send` delivers one message and says whether it was delivered."""
        self._send = send

    def sync(self, conn: sqlite3.Connection, stamp: str) -> None:
        rows = conn.execute(
            "SELECT id, heartbeat, protection_alerted_at FROM managed_devices WHERE heartbeat IS NOT NULL"
        ).fetchall()

        # A parent's bypass is neither on nor off, and has its own alerts.
        states = [(row["id"], protection(row["heartbeat"]), row["protection_alerted_at"]) for row in rows]
        changed = [phone for phone, state, alerted_at in states if state == OFF and alerted_at is None]
        back = [phone for phone, state, alerted_at in states if state == ON and alerted_at is not None]

        self._alert(conn, PROTECTION_CHANGED, changed, stamp)
        self._alert(conn, PROTECTION_BACK, back, None)

    def _alert(self, conn: sqlite3.Connection, message: str, ids: list[int], alerted_at: str | None) -> None:
        """Marked only once delivered, so a failed send is tried again."""
        if not ids or not self._send(conn, message):
            return

        with db.transaction(conn):
            conn.executemany("UPDATE managed_devices SET protection_alerted_at = ? WHERE id = ?",
                             [(alerted_at, i) for i in ids])
