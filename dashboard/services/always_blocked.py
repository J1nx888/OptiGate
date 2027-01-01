"""Who each category blocks at all times, by its own access (Everyone, people,
groups, devices), as a schedule's Categories card shows it: a schedule only
adds categories while it is on. A turned-off blocked service has no domains,
so it blocks no one."""
from __future__ import annotations

import sqlite3

from services.access import AccessLinks
from services.applies_to import AppliesTo

CATEGORY_ACCESS = AccessLinks("categories", "category_id", "category_users", "category_groups", "category_devices")


class AlwaysBlocked:
    """Every category's all-time targets, read once."""

    def __init__(self, conn: sqlite3.Connection):
        self._everyone: set[int] = set()
        self._off: set[int] = set()
        for row in conn.execute("SELECT id, is_global, service_id, service_enabled FROM categories"):
            if row["service_id"] is not None and not row["service_enabled"]:
                self._off.add(row["id"])
            elif row["is_global"]:
                self._everyone.add(row["id"])

        self._applies_to = AppliesTo(conn, CATEGORY_ACCESS)

    def of(self, category_id: int) -> dict:
        """{"everyone": bool, "names": [...]}: names are people, then groups, then devices."""
        if category_id in self._off:
            return {"everyone": False, "names": []}

        return {"everyone": category_id in self._everyone, "names": self._applies_to.names(category_id)}
