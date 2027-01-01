"""common/db.py's _migrate_yt_search_links(): yt_searches.source gains
'link' (a video looked up for a link pasted on the Kids Check page) on a
database created before it, keeping every row."""
from __future__ import annotations

import sqlite3

import pytest

import db


def _as_before_links(conn) -> None:
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'yt_searches'").fetchone()["sql"]
    conn.execute("ALTER TABLE yt_searches RENAME TO yt_searches_new")
    conn.execute(sql.replace(", 'link'", "").replace("'link'", ""))
    conn.execute("INSERT INTO yt_searches SELECT * FROM yt_searches_new")
    conn.execute("DROP TABLE yt_searches_new")
    conn.commit()


def _search(conn, source: str) -> None:
    conn.execute("INSERT INTO yt_searches (ts, quota_day, user_id, query, normalized_query, source) "
                 "VALUES (?, '2026-10-29', 1, 'robots', 'robots', ?)", (db.now_iso(), source))


def test_migrate_lets_a_link_be_recorded_and_keeps_the_searches(conn):
    _search(conn, "live")
    _as_before_links(conn)
    with pytest.raises(sqlite3.IntegrityError):
        _search(conn, "link")

    db._migrate(conn)
    db._migrate(conn)  # every start: runs once

    _search(conn, "link")
    assert [r[0] for r in conn.execute("SELECT source FROM yt_searches ORDER BY id")] == ["live", "link"]
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'idx_yt_searches_user_day'").fetchone()
