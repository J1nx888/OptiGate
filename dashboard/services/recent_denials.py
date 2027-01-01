"""Which refusal the /blocked page is about."""
from __future__ import annotations

import sqlite3

from services.report import BLOCK_PAGE_TEXTS, UNAPPROVABLE_REASONS


class RecentDenials:
    """One device's refusals for a person since a moment, newest first."""

    _MATCH = "allowed = 0 AND user_id IS NOT NULL AND ip_address = ? AND ts >= ?"

    def __init__(self, conn: sqlite3.Connection, client_ip: str, since: str):
        self._conn = conn
        self._key = (client_ip, since)

    def for_block_page(self) -> sqlite3.Row | None:
        """The newest. A page also asks for things of its own that no
        approval can fix, so the newest one the same person can ask for at
        the same site comes before such a refusal (internal #612)."""
        newest = self._conn.execute(
            f"SELECT * FROM access_log WHERE {self._MATCH} ORDER BY id DESC LIMIT 1", self._key,
        ).fetchone()

        if newest is None or not self._may_give_way(newest["reason"]):
            return newest

        return self._newest_approvable_like(newest) or newest

    @staticmethod
    def _may_give_way(reason: str) -> bool:
        return reason in UNAPPROVABLE_REASONS and reason not in BLOCK_PAGE_TEXTS

    def _newest_approvable_like(self, denial: sqlite3.Row) -> sqlite3.Row | None:
        rows = self._conn.execute(
            f"SELECT * FROM access_log WHERE {self._MATCH} AND user_id = ? AND domain = ? ORDER BY id DESC",
            (*self._key, denial["user_id"], denial["domain"]),
        )
        return next((row for row in rows if row["reason"] not in UNAPPROVABLE_REASONS), None)
