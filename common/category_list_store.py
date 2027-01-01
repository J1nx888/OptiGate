#!/usr/bin/env python3
"""Writes a category's subscription list into category_domains without
holding SQLite's one write lock for long.

A list sync used to delete and re-insert every row of the list in one
transaction: 953K rows held the lock for seconds and grew the WAL by
over 100 MB (internal #166). Upstream lists change by a small fraction, so
this applies only the difference, in short transactions.
"""
from __future__ import annotations

import sqlite3

import db


class CategoryListStore:
    """Writer: brings one category's `source='subscription'` rows in line
    with a freshly fetched list. `source='manual'` rows are never touched."""

    CHUNK_ROWS = 5000

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def replace_subscription(self, category_id: int, patterns: list[str], content_hash: str, now: str) -> None:
        """Applies the difference between the stored list and `patterns`.

        The difference is worked out in this connection's temp database,
        which takes no write lock on the shared file. It is then applied
        `CHUNK_ROWS` at a time, each chunk its own transaction, so other
        writers get the lock in between. The hash is written last: a sync
        cut short leaves the old hash, and the next run finishes the job.
        While chunks are being applied the category is briefly a mix of
        the old and new lists."""
        self._stage(category_id, patterns)
        try:
            self._apply(
                "DELETE FROM category_domains WHERE id IN (SELECT row_id FROM temp.gone WHERE n > ? AND n <= ?)",
                (),
                self._count("gone"),
            )
            self._apply(
                "INSERT OR IGNORE INTO category_domains (category_id, pattern, source, created_at) "
                "SELECT ?, pattern, 'subscription', ? FROM temp.fresh WHERE n > ? AND n <= ?",
                (category_id, now),
                self._count("fresh"),
            )
            with db.transaction(self._conn):
                self._conn.execute(
                    "UPDATE categories SET last_synced_at = ?, last_subscription_hash = ? WHERE id = ?",
                    (now, content_hash, category_id),
                )
                # The whole new list is in: the DNS plugin's copy is re-exported
                # (controller/dns_sets.py). Also when no chunk ran: a sync cut
                # short after its last chunk is finished here.
                db.bump_category_domains_version(self._conn, category_id)
        finally:
            self._unstage()

    def delete_all_rows(self, category_id: int) -> int:
        """Removes every row of a category, before the category itself goes:
        the cascade would otherwise delete them all in one statement."""
        deleted = db.delete_in_chunks(
            self._conn, "category_domains", "category_id = ?", (category_id,), chunk_rows=self.CHUNK_ROWS,
        )
        if deleted:
            # Once the last chunk is gone; it matters if the category row survives.
            db.bump_category_domains_version(self._conn, category_id)
        return deleted

    def _stage(self, category_id: int, patterns: list[str]) -> None:
        """temp.gone: stored subscription rows no longer in the list.
        temp.fresh: listed patterns the category has no row for at all (a
        manual row for the same pattern stays manual)."""
        self._unstage()
        self._conn.execute("CREATE TEMP TABLE incoming (pattern TEXT PRIMARY KEY) WITHOUT ROWID")
        # A plain BEGIN: BEGIN IMMEDIATE would take the shared file's
        # write lock, and this only writes the temp database.
        self._conn.execute("BEGIN")
        try:
            self._conn.executemany(
                "INSERT OR IGNORE INTO temp.incoming (pattern) VALUES (?)", ((pattern,) for pattern in patterns)
            )
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

        self._conn.execute("CREATE TEMP TABLE gone (n INTEGER PRIMARY KEY, row_id INTEGER NOT NULL)")
        self._conn.execute(
            "INSERT INTO temp.gone (row_id) SELECT cd.id FROM category_domains cd "
            "WHERE cd.category_id = ? AND cd.source = 'subscription' "
            "AND NOT EXISTS (SELECT 1 FROM temp.incoming i WHERE i.pattern = cd.pattern)",
            (category_id,),
        )
        self._conn.execute("CREATE TEMP TABLE fresh (n INTEGER PRIMARY KEY, pattern TEXT NOT NULL)")
        self._conn.execute(
            "INSERT INTO temp.fresh (pattern) SELECT i.pattern FROM temp.incoming i "
            "WHERE NOT EXISTS (SELECT 1 FROM category_domains cd WHERE cd.category_id = ? AND cd.pattern = i.pattern)",
            (category_id,),
        )

    def _unstage(self) -> None:
        for table in ("incoming", "gone", "fresh"):
            self._conn.execute(f"DROP TABLE IF EXISTS temp.{table}")

    def _count(self, table: str) -> int:
        return self._conn.execute(f"SELECT COALESCE(MAX(n), 0) FROM temp.{table}").fetchone()[0]

    def _apply(self, sql: str, leading_params: tuple, rows: int) -> None:
        """Runs `sql` over rows 1..`rows` of a staged table, one short
        transaction per chunk."""
        for start in range(0, rows, self.CHUNK_ROWS):
            with db.transaction(self._conn):
                self._conn.execute(sql, (*leading_params, start, start + self.CHUNK_ROWS))
