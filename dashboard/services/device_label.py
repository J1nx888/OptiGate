"""A device's name as Events entries and notices give it."""
from __future__ import annotations

import sqlite3


class DeviceLabel:
    """The device's label, or its MAC address when it has none."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def of(self, device_id: int) -> str:
        row = self._conn.execute(
            "SELECT COALESCE(NULLIF(label, ''), mac_address) FROM devices WHERE id = ?", (device_id,),
        ).fetchone()
        return row[0] if row else f"device {device_id}"
