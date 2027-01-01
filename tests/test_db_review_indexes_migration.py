"""The indexes and planner statistics from the 2026-10-04 SQL review
(internal #166, the internal database review section 5)."""
from __future__ import annotations

import sqlite3

import db

NEW_INDEXES = (
    "idx_category_domains_manual", "idx_yt_videos_everyone", "idx_yt_videos_synced",
    "idx_access_log_reason_ts", "idx_access_log_device_ts",
)


def _index_names(connection) -> set[str]:
    return {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}


def _plan(connection, sql, params=()) -> str:
    return " | ".join(r["detail"] for r in connection.execute("EXPLAIN QUERY PLAN " + sql, params))


def test_a_fresh_database_has_the_review_indexes(conn):
    assert set(NEW_INDEXES) <= _index_names(conn)


def test_an_existing_database_gains_the_review_indexes_and_keeps_its_rows(conn):
    category = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES ('Games', 0, ?)", (db.now_iso(),)
    ).lastrowid
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, 'a\\.example', 'manual', ?)",
        (category, db.now_iso()),
    )
    for name in NEW_INDEXES:
        conn.execute(f"DROP INDEX {name}")

    db.init_db(conn)

    assert set(NEW_INDEXES) <= _index_names(conn)
    assert conn.execute("SELECT COUNT(*) FROM category_domains").fetchone()[0] == 1


def test_the_category_lookups_slow_path_reads_only_manual_rows(conn):
    plan = _plan(
        conn,
        "SELECT category_id, pattern FROM category_domains "
        "WHERE category_id IN (?, ?) AND source = 'manual' AND pattern GLOB '*[*+?(|[]*'",
        (1, 2),
    )
    assert "idx_category_domains_manual" in plan


def test_the_startup_scan_for_legacy_patterns_reads_only_manual_rows(conn):
    plan = _plan(conn, "SELECT id, pattern FROM category_domains WHERE source = 'manual'")
    assert "idx_category_domains_manual" in plan


def test_the_everyone_lookup_and_the_prune_use_their_indexes(conn):
    assert "idx_yt_videos_everyone" in _plan(conn, "SELECT video_id FROM yt_videos WHERE everyone = 1")
    assert "idx_yt_videos_synced" in _plan(
        conn, "SELECT video_id FROM yt_videos WHERE everyone = 0 AND last_synced_at < ?", ("2026-01-01T00:00:00Z",)
    )


def test_the_retention_delete_and_the_reports_device_filter_use_their_indexes(conn):
    assert "idx_access_log_reason_ts" in _plan(
        conn, "DELETE FROM access_log WHERE reason = ? AND ts < ?", ("dns_tier_allowed", "2026-01-01T00:00:00Z")
    )
    assert "idx_access_log_device_ts" in _plan(
        conn, "SELECT COUNT(*) FROM access_log WHERE ts >= ? AND device_id = ?", ("2026-01-01T00:00:00Z", 1)
    )


def test_planner_statistics_are_gathered_once_and_survive_another_start(conn):
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone()

    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    db.init_db(conn)
    conn.set_trace_callback(None)

    assert not [s for s in statements if s.strip().upper() == "ANALYZE"]


def test_optimize_runs_on_a_plain_connection(conn):
    db.optimize(conn)


def test_a_database_without_statistics_gets_them(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA)
    old.commit()
    old.close()

    connection = db.get_conn()
    try:
        assert not connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone()
        db.init_db(connection)
        assert connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone()
    finally:
        connection.close()
