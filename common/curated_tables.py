"""Three tables every curated integration keeps in the same shape: the
household block list, the watch log and the API call log. Each
integration describes its own tables once and gets the same reads and
writes; what is blocked, played or called stays the integration's.

    block list     (kind, target_id, title, <parent>, <parent title>,
                    created_at), primary key (kind, target_id). An
                    item's parent (a video's channel) blocks it too.
    watch log      (id, ts, device_id, user_id, <item>, event,
                    position_seconds)
    API call log   (id, ts, quota_day, method, units, purpose, user_id,
                    device_id, outcome, detail)

Table and column names come from code, never from a request, so they are
formatted into the SQL; every value is a parameter."""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass

import db

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class BlockList:
    table: str
    # The kind a parent is (YouTube's "channel"), and the block list's
    # columns holding an item's parent id and title.
    parent_kind: str
    parent_column: str
    parent_title_column: str

    def ids(self, conn: sqlite3.Connection, kind: str) -> set[str]:
        """Every blocked target id of one kind."""
        return {row[0] for row in conn.execute(f"SELECT target_id FROM {self.table} WHERE kind = ?", (kind,))}

    def titles(self, conn: sqlite3.Connection, kind: str) -> dict[str, str]:
        """Every blocked target of one kind: {target_id: title}."""
        return dict(conn.execute(f"SELECT target_id, title FROM {self.table} WHERE kind = ?", (kind,)).fetchall())

    def has(self, conn: sqlite3.Connection, kind: str, target_id: str) -> bool:
        """Whether this one target is on the list (its parent aside)."""
        return conn.execute(
            f"SELECT 1 FROM {self.table} WHERE kind = ? AND target_id = ?", (kind, target_id)
        ).fetchone() is not None

    def blocks(self, conn: sqlite3.Connection, item_kind: str, item_id: str | None, parent_id: str | None) -> bool:
        """Whether this item, or the parent it belongs to, is blocked."""
        row = conn.execute(
            f"SELECT 1 FROM {self.table} WHERE (kind = ? AND target_id = ?) "
            "OR (kind = ? AND target_id = ?) LIMIT 1",
            (item_kind, item_id or "", self.parent_kind, parent_id or ""),
        ).fetchone()
        return row is not None

    def not_blocked_sql(self, item_kind: str, item_column: str, parent_column: str) -> str:
        """SQL for "this row (with these id columns) isn't blocked"."""
        return (
            f"{item_column} NOT IN (SELECT target_id FROM {self.table} WHERE kind = '{item_kind}') "
            f"AND {parent_column} NOT IN (SELECT target_id FROM {self.table} WHERE kind = '{self.parent_kind}')"
        )

    def entries(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        """The list, newest first."""
        return conn.execute(f"SELECT * FROM {self.table} ORDER BY created_at DESC, title COLLATE NOCASE").fetchall()

    def add(self, conn: sqlite3.Connection, kind: str, target_id: str, title: str,
            parent_id: str | None, parent_title: str | None, now: str) -> None:
        """Block it; blocking it again only refreshes the title."""
        conn.execute(
            f"INSERT INTO {self.table} (kind, target_id, title, {self.parent_column}, {self.parent_title_column}, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(kind, target_id) DO UPDATE SET title = excluded.title",
            (kind, target_id, title, parent_id, parent_title, now),
        )

    def title(self, conn: sqlite3.Connection, kind: str, target_id: str) -> str | None:
        """Its title when it is on the list, else None."""
        row = conn.execute(
            f"SELECT title FROM {self.table} WHERE kind = ? AND target_id = ?", (kind, target_id)
        ).fetchone()
        return None if row is None else row["title"]

    def remove(self, conn: sqlite3.Connection, kind: str, target_id: str) -> None:
        conn.execute(f"DELETE FROM {self.table} WHERE kind = ? AND target_id = ?", (kind, target_id))


@dataclass(frozen=True)
class WatchLog:
    """What the Watch page played. `item_column` holds what was played."""
    table: str
    item_column: str
    events: tuple[str, ...]

    def record(self, conn: sqlite3.Connection, device_id: int | None, user_id: int | None, item_id: str,
               event: str, position: float | None) -> None:
        """One event. The caller checks `event` against `events` first."""
        conn.execute(
            f"INSERT INTO {self.table} (ts, device_id, user_id, {self.item_column}, event, position_seconds) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (db.now_iso(), device_id, user_id, item_id, event, position),
        )

    def prune(self, conn: sqlite3.Connection, before: str) -> None:
        conn.execute(f"DELETE FROM {self.table} WHERE ts < ?", (before,))


@dataclass(frozen=True)
class ApiCallLog:
    """One row per request to the platform's API; the usage card and the
    quota guard read it."""
    table: str

    def record(self, conn: sqlite3.Connection, day: str, method: str, units: int, purpose: str, outcome: str,
               user_id: int | None, device_id: int | None, detail: str | None) -> None:
        """Never lets bookkeeping break the request itself."""
        try:
            conn.execute(
                f"INSERT INTO {self.table} (ts, quota_day, method, units, purpose, user_id, device_id, outcome, "
                "detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (db.now_iso(), day, method, units, purpose, user_id, device_id, outcome,
                 detail[:200] if detail else None),
            )
        except sqlite3.Error as exc:
            log.warning("%s: could not record a %s call: %s", self.table, method, exc)

    def units(self, conn: sqlite3.Connection, day: str, method: str, *, only: bool) -> int:
        """Units spent on `day` by `method` (only=True) or by every other
        method (only=False)."""
        op = "=" if only else "<>"
        row = conn.execute(
            f"SELECT COALESCE(SUM(units), 0) FROM {self.table} WHERE quota_day = ? AND method {op} ?", (day, method)
        ).fetchone()
        return int(row[0])

    def units_by_day_and_purpose(self, conn: sqlite3.Connection, first_day: str) -> list[sqlite3.Row]:
        return conn.execute(
            f"SELECT quota_day, purpose, SUM(units) AS units FROM {self.table} WHERE quota_day >= ? "
            "GROUP BY quota_day, purpose", (first_day,),
        ).fetchall()

    def last_error(self, conn: sqlite3.Connection) -> sqlite3.Row | None:
        return conn.execute(
            f"SELECT ts, method, purpose, outcome, detail FROM {self.table} WHERE outcome <> 'ok' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def prune(self, conn: sqlite3.Connection, before: str) -> None:
        conn.execute(f"DELETE FROM {self.table} WHERE ts < ?", (before,))
