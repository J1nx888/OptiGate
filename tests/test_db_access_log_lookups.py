"""Migration 8's partial indexes for the access_log lookups that read the
whole table before internal #463: the Kids Dashboard's answered requests
(tests/test_kid_home.py checks its reads) and the Report's show titles."""
from __future__ import annotations

import db

NEW_INDEXES = ("idx_access_log_answered", "idx_access_log_series")
SINCE = "2026-01-01T00:00:00Z"


def _index_names(connection) -> set[str]:
    return {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}


def _plan(connection, sql, params=()) -> str:
    return " | ".join(r["detail"] for r in connection.execute("EXPLAIN QUERY PLAN " + sql, params))


def test_a_fresh_database_has_the_indexes(conn):
    assert set(NEW_INDEXES) <= _index_names(conn)


def test_an_existing_database_gains_them_and_keeps_its_rows(conn):
    conn.execute(
        "INSERT INTO access_log (ts, username, domain, allowed, series_id) VALUES (?, 'kid', 'a.example', 0, 'S1')",
        (SINCE,),
    )
    for name in NEW_INDEXES:
        conn.execute(f"DROP INDEX {name}")
    conn.execute("PRAGMA user_version = 7")

    db.init_db(conn)

    assert set(NEW_INDEXES) <= _index_names(conn)
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 1


def test_naming_a_show_on_its_rows_reads_the_series_index(conn):
    plan = _plan(
        conn,
        "UPDATE access_log SET series_name = ? WHERE series_id = ? AND (series_name IS NULL OR series_name = '')",
        ("Show", "S1"),
    )
    assert "idx_access_log_series" in plan
