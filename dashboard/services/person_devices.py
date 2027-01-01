"""Each person's devices, for an integration's People card."""
from __future__ import annotations

import sqlite3
from collections import defaultdict

from policy_class import bump_eligible


class PersonDevices:
    """The devices of every person, ignored ones left out. `bump_eligible`
    is False where the proxy can't check the integration."""

    _SQL = (
        "SELECT d.id, d.label, d.mac_address, d.user_id, d.group_id, d.ignored, d.quarantined_at, "
        "d.is_authenticated, d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login, "
        "COALESCE(g.ignored, 0) AS group_ignored "
        "FROM devices d LEFT JOIN groups g ON g.id = d.group_id "
        "WHERE d.user_id IS NOT NULL AND d.ignored = 0 ORDER BY d.label COLLATE NOCASE, d.mac_address"
    )

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def by_user(self) -> dict[int, list[dict]]:
        """A person without devices gets an empty list."""
        devices: dict[int, list[dict]] = defaultdict(list)
        for row in self._conn.execute(self._SQL):
            devices[row["user_id"]].append(self._json(row))
        return devices

    @staticmethod
    def _json(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "label": row["label"] or row["mac_address"],
                "bump_eligible": bump_eligible(row, bool(row["group_ignored"]))}
