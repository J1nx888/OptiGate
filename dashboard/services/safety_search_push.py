"""Whether a managed phone's search alerts push (internal #535,
the internal design notes 11.2; owner, 2026-12-04).

Off by default: a search alert is listed only, whatever its categories
say. On, it follows its categories like any other alert
(services/safety_categories.py). It changes only what a parent is told,
so the phone needn't hear of it. Every change is an Events entry.
"""
from __future__ import annotations

import sqlite3

import db
import system_events
from services.device_label import DeviceLabel
from services.phone_safety import EVENT_SOURCE
from services.result import Notice, ServiceError


class SafetySearchPush:
    """A parent's choice, per managed phone, whether its search alerts push."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, push: bool, viewer: str) -> Notice:
        """The same choice again changes nothing."""
        row = self._conn.execute(
            "SELECT id, safety_push_searches FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        if row is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        if bool(row["safety_push_searches"]) != push:
            with db.transaction(self._conn):
                self._conn.execute("UPDATE managed_devices SET safety_push_searches = ? WHERE id = ?",
                                   (int(push), row["id"]))
            label = DeviceLabel(self._conn).of(device_id)
            told = "pushed" if push else "listed only"
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"{viewer} set {label}'s search alerts to be {told}.")
        return Notice("managed.safety.search_push_set", "Saved.")

    def pushes(self, managed_id: int) -> bool:
        row = self._conn.execute(
            "SELECT safety_push_searches FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        return bool(row and row["safety_push_searches"])

    def status(self, device_id: int) -> bool:
        """For the device page."""
        row = self._conn.execute(
            "SELECT safety_push_searches FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        return bool(row and row["safety_push_searches"])
