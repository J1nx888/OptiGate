"""The safety alerts' numbers (internal #534). SQLite gives a deleted row's
number out again, and a page left open, or an Events entry, would then
mean another alert than it says."""
from __future__ import annotations

import sqlite3

import db


class AlertNumbers:
    """Each number once, ever. Used inside the transaction that keeps the alerts."""

    SETTING = "safety_alert_last_number"

    _NONE_YET = "0"

    def __init__(self, conn: sqlite3.Connection) -> None:
        if not conn.in_transaction:
            raise ValueError("the numbers are given out inside a transaction")
        self._conn = conn

    def next(self) -> int:
        last = max(int(db.get_setting(self._conn, self.SETTING, self._NONE_YET)), self._highest_kept())

        return last + 1

    def used(self, number: int) -> None:
        db.set_setting(self._conn, self.SETTING, str(number))

    def _highest_kept(self) -> int:
        return self._conn.execute("SELECT COALESCE(MAX(id), 0) FROM managed_safety_alerts").fetchone()[0]
