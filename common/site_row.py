#!/usr/bin/env python3
"""One site's `domains` row, lent to an integration and given back (internal #823).

Stdlib only: copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import sqlite3
from dataclasses import replace

import db
from own_rule import OwnRule


class SiteRow:
    """Call inside the caller's transaction. The row is an integration's
    while `protected` is 1 and it has the integration's `kind`."""

    def __init__(self, conn: sqlite3.Connection, pattern: str, kind: str = "generic") -> None:
        self._conn = conn
        self._pattern = pattern
        self._kind = kind

    def is_taken(self) -> bool:
        row = self._row()
        return row is not None and self._is_the_integrations(row)

    def is_free(self) -> bool:
        return self._row() is None

    def take(self, mode: str, note: str | None) -> int:
        """The integration's row, for everyone; a parent's own rule is set
        aside. Returns its id."""
        row = self._row()

        if row is None:
            return self._conn.execute(
                "INSERT INTO domains (pattern, mode, kind, is_global, protected, note, created_at) "
                "VALUES (?, ?, ?, 1, 1, ?, ?)",
                (self._pattern, mode, self._kind, note, db.now_iso()),
            ).lastrowid

        if not self._is_the_integrations(row):
            self._set_aside(row, note)

        self._conn.execute(
            "UPDATE domains SET mode = ?, kind = ?, is_global = 1, protected = 1 WHERE id = ? "
            "AND (mode, kind, is_global, protected) != (?, ?, 1, 1)",
            (mode, self._kind, row["id"], mode, self._kind),
        )
        return row["id"]

    def give_back(self) -> None:
        """The parent's own rule as it was, or no row when there was none.
        A row the integration never took is left alone."""
        row = self._row()

        if row is None or not self._is_the_integrations(row):
            return

        if row["own_rule"] is None:
            self._conn.execute("DELETE FROM domains WHERE id = ?", (row["id"],))
            return

        rule = OwnRule.from_json(row["own_rule"])
        self._conn.execute(
            "UPDATE domains SET mode = ?, kind = 'generic', is_global = ?, protected = 0, note = ?, own_rule = NULL "
            "WHERE id = ?",
            (rule.mode, int(rule.is_global), rule.note, row["id"]),
        )
        self.replace_paths(row["id"], rule.paths)

    def open_for_everyone(self) -> None:
        """The parent's rule that was set aside, if any, now opens the site for everyone."""
        row = self._row()

        if row is not None and row["own_rule"] is not None:
            rule = replace(OwnRule.from_json(row["own_rule"]), is_global=True)
            self._conn.execute("UPDATE domains SET own_rule = ? WHERE id = ?", (rule.to_json(), row["id"]))

    def replace_paths(self, domain_id: int, paths: tuple[str, ...] | list[str]) -> None:
        self._conn.execute("DELETE FROM domain_paths WHERE domain_id = ?", (domain_id,))
        self._conn.executemany(
            "INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
            [(domain_id, path) for path in paths],
        )

    def _row(self) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM domains WHERE pattern = ?", (self._pattern,)).fetchone()

    def _is_the_integrations(self, row: sqlite3.Row) -> bool:
        return bool(row["protected"]) and row["kind"] == self._kind

    def _set_aside(self, row: sqlite3.Row, note: str | None) -> None:
        paths = tuple(
            path["pattern"] for path in self._conn.execute(
                "SELECT pattern FROM domain_paths WHERE domain_id = ? ORDER BY id", (row["id"],))
        )
        rule = OwnRule(row["mode"], bool(row["is_global"]), row["note"], paths)

        self._conn.execute(
            "UPDATE domains SET own_rule = ?, note = ? WHERE id = ?", (rule.to_json(), note, row["id"]),
        )
        self.replace_paths(row["id"], ())
