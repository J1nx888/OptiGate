"""The managed phones that stopped checking in while their tunnel stayed
connected, by name, for every page's banner: the parents' push names none.
controller/managed_checkins.py raises and clears the alert."""
from __future__ import annotations

import sqlite3

import tunnel
from services.device_label import DeviceLabel


class StoppedCheckins:
    """Reads `managed_devices.checkins_alerted_at`."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def all(self) -> list[dict]:
        """[{device_id, label, last_check_in}] by name; `last_check_in` is when the box last heard one.
        Empty while the feature is off, when nothing raises or clears it."""
        if not tunnel.enabled(self._conn):
            return []

        rows = self._conn.execute(
            "SELECT device_id, heartbeat_at FROM managed_devices WHERE checkins_alerted_at IS NOT NULL"
        ).fetchall()
        labels = DeviceLabel(self._conn)

        phones = [
            {"device_id": row["device_id"], "label": labels.of(row["device_id"]), "last_check_in": row["heartbeat_at"]}
            for row in rows
        ]
        return sorted(phones, key=lambda phone: phone["label"].casefold())
