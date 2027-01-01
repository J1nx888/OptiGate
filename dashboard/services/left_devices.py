"""The devices a deleted child or group leaves without an owner (internal #771)."""
from __future__ import annotations

import sqlite3

from services.devices import DEVICE_LIST_SELECT, preview_list
from services.pauses import Pauses
from services.result import Notice


class LeftDevices:
    """Made before the owner is deleted, in the same transaction, to know whose the devices were."""

    def __init__(self, conn: sqlite3.Connection, owner_column: str, owner_id: int) -> None:
        """`owner_column`: user_id or group_id, never from a request."""
        self._conn = conn
        self._ids = [row["id"] for row in conn.execute(
            f"SELECT id FROM devices WHERE {owner_column} = ? AND ignored = 0", (owner_id,))]
        conn.executemany("UPDATE devices SET needs_owner = 1 WHERE id = ?", [(each,) for each in self._ids])

    def notices(self) -> list[Notice]:
        """Once the owner is gone: which devices have none now, and which of them are still paused."""
        if not self._ids:
            return []
        rows = self._conn.execute(
            f"{DEVICE_LIST_SELECT} WHERE d.id IN ({','.join('?' * len(self._ids))}) "
            "ORDER BY COALESCE(d.label, d.mac_address) COLLATE NOCASE", self._ids).fetchall()
        pauses = Pauses(self._conn)
        paused = [row for row in rows if pauses.of_device(row, bool(row["group_ignored"]))]

        notices = [Notice("devices.left.no_owner", f" No owner now: {self._names(rows)}.",
                          {"names": self._names(rows)})]
        if paused:
            notices.append(Notice("devices.left.still_paused", f" Still paused: {self._names(paused)}.",
                                  {"names": self._names(paused)}))
        return notices

    @staticmethod
    def _names(rows: list[sqlite3.Row]) -> str:
        return preview_list([row["label"] or row["mac_address"] for row in rows])
