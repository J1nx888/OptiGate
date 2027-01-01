"""Home's search box (internal #771): people, devices, sites, apps and rules by
name. The menu's own pages are matched in the browser."""
from __future__ import annotations

import sqlite3

from services.patterns import like_contains, pattern_json, pattern_search_sql


class Search:
    """What one typed text finds, at most `PER_KIND` of each kind."""

    PER_KIND = 6

    # Each kind found by name alone: its table and name column.
    _NAMED = {
        "person": ("users", "display_name"),
        "group": ("groups", "name"),
        "category": ("categories", "name"),
        "schedule": ("schedules", "name"),
    }

    def __init__(self, conn: sqlite3.Connection, text: str) -> None:
        self._conn = conn
        self._text = text.strip()

    def results(self) -> list[dict]:
        """[{kind, id, label, detail}]: `detail` tells two of a name apart."""
        if not self._text:
            return []
        return [
            *self._named("person"), *self._devices(), *self._apps(), *self._sites("site", "domains"),
            *self._sites("always_allowed", "adguard_allowlist"), *self._named("category"),
            *self._named("schedule"), *self._named("group"),
        ]

    def _named(self, kind: str) -> list[dict]:
        table, column = self._NAMED[kind]
        rows = self._conn.execute(
            f"SELECT id, {column} AS label FROM {table} WHERE {column} LIKE ? ESCAPE '\\' "
            f"ORDER BY label COLLATE NOCASE LIMIT ?",
            (like_contains(self._text), self.PER_KIND),
        )
        return [self._result(kind, row["id"], row["label"]) for row in rows]

    def _devices(self) -> list[dict]:
        like = like_contains(self._text)
        rows = self._conn.execute(
            "SELECT d.id, COALESCE(NULLIF(d.label, ''), d.mac_address) AS label, u.display_name AS person "
            "FROM devices d LEFT JOIN users u ON u.id = d.user_id "
            "WHERE d.label LIKE ? ESCAPE '\\' OR d.mac_address LIKE ? ESCAPE '\\' OR EXISTS ("
            "SELECT 1 FROM device_bindings b WHERE b.mac_address = d.mac_address "
            "AND (b.ipv4_address LIKE ? ESCAPE '\\' OR b.hostname LIKE ? ESCAPE '\\')) "
            "ORDER BY label COLLATE NOCASE LIMIT ?",
            (like, like, like, like, self.PER_KIND),
        )
        return [self._result("device", row["id"], row["label"], row["person"]) for row in rows]

    def _apps(self) -> list[dict]:
        """An app opens the phone it is on."""
        rows = self._conn.execute(
            "SELECT m.device_id, a.label, COALESCE(NULLIF(d.label, ''), d.mac_address) AS phone "
            "FROM managed_device_apps a JOIN managed_devices m ON m.id = a.managed_device_id "
            "JOIN devices d ON d.id = m.device_id WHERE a.label LIKE ? ESCAPE '\\' "
            "ORDER BY a.label COLLATE NOCASE, phone COLLATE NOCASE LIMIT ?",
            (like_contains(self._text), self.PER_KIND),
        )
        return [self._result("app", row["device_id"], row["label"], row["phone"]) for row in rows]

    def _sites(self, kind: str, table: str) -> list[dict]:
        condition, params = pattern_search_sql("pattern", self._text)
        rows = self._conn.execute(
            f"SELECT id, pattern FROM {table} WHERE {condition} ORDER BY pattern LIMIT ?", (*params, self.PER_KIND),
        )
        return [self._result(kind, row["id"], pattern_json(row["pattern"])["pattern_display"]) for row in rows]

    @staticmethod
    def _result(kind: str, item_id: int, label: str, detail: str | None = None) -> dict:
        return {"kind": kind, "id": item_id, "label": label, "detail": detail}
