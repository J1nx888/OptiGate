"""The rows behind a "Nobody is watching these" card (internal #139, internal #226):
one per approval no switched-on person still has, with `since` (when it
lost its last watcher) and `kept_at` (when a parent last chose Keep).

YouTube keeps them in `yt_unwatched`, every other integration in
`integration_unwatched` with its key in `integration`; this class is the
bookkeeping both share. Working out who has what stays with each caller.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator

STAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class DueRow:
    """A row the card shows: never kept, or kept REMIND_DAYS or more ago
    (`reminder`: it is being raised again)."""

    kind: str
    target_id: str
    since: str
    days: int
    reminder: bool


class UnwatchedRows:
    """One table's rows for one integration. `scope` is the columns that
    pick the integration's rows out of a shared table (empty for
    YouTube's own); the table and columns are this code's, never input."""

    REMIND_DAYS = 30

    def __init__(self, conn: sqlite3.Connection, table: str, scope: dict[str, str],
                 now: datetime | None = None) -> None:
        self._conn = conn
        self._table = table
        self._scope = scope
        self._now = now or datetime.now(timezone.utc)

    @property
    def stamp(self) -> str:
        """Now, as the rows store it."""
        return self._now.strftime(STAMP_FORMAT)

    def changes(self, kind: str, unwatched: set[str]) -> list[tuple[str, tuple]]:
        """The statements that make this kind's rows exactly `unwatched`:
        a new row's `since` is now, and a row whose approval gained a
        watcher (or is gone) is deleted."""
        where, params = self._where(kind=kind)
        known = {row[0] for row in self._conn.execute(f"SELECT target_id FROM {self._table} WHERE {where}", params)}
        changes: list[tuple[str, tuple]] = []

        for target_id in sorted(known - unwatched):
            changes.append((f"DELETE FROM {self._table} WHERE {where} AND target_id = ?", (*params, target_id)))

        columns = [*self._scope, "kind", "target_id", "since"]
        for target_id in sorted(unwatched - known):
            changes.append((
                f"INSERT OR IGNORE INTO {self._table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                (*self._scope.values(), kind, target_id, self.stamp),
            ))

        return changes

    def due(self, kind: str | None = None) -> Iterator[DueRow]:
        """The rows the card shows, oldest first; every kind when `kind`
        is None."""
        where, params = self._where(kind=kind)

        for row in self._conn.execute(
            f"SELECT kind, target_id, since, kept_at FROM {self._table} WHERE {where} "
            "ORDER BY since, kind, target_id", params,
        ).fetchall():
            kept_days = self._days_since(row["kept_at"]) if row["kept_at"] else None
            if kept_days is not None and kept_days < self.REMIND_DAYS:
                continue

            yield DueRow(row["kind"], row["target_id"], row["since"], max(0, self._days_since(row["since"])),
                         kept_days is not None)

    def keep(self, kind: str, target_id: str) -> bool:
        """Hides the row for REMIND_DAYS; False when there is none. Inside
        the caller's transaction."""
        where, params = self._where(kind=kind)
        return bool(self._conn.execute(
            f"UPDATE {self._table} SET kept_at = ? WHERE {where} AND target_id = ?",
            (self.stamp, *params, target_id),
        ).rowcount)

    def _where(self, kind: str | None) -> tuple[str, tuple]:
        filters = dict(self._scope)
        if kind is not None:
            filters["kind"] = kind
        if not filters:
            return "1 = 1", ()

        return " AND ".join(f"{column} = ?" for column in filters), tuple(filters.values())

    def _days_since(self, stamp: str) -> int:
        return (self._now - datetime.strptime(stamp, STAMP_FORMAT).replace(tzinfo=timezone.utc)).days
