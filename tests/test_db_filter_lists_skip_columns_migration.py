"""common/db.py: filter_lists.skipped_by (a list's skipped rules by reason, a JSON object) and
filter_lists.excluded_count (its lines a !#if left out) exist on a fresh database and are added to an
older one."""
from __future__ import annotations

import db


def _add_list(conn) -> int:
    return conn.execute(
        "INSERT INTO filter_lists (name, url, skipped_count, created_at) VALUES ('Ads', 'https://lists.example/a.txt', 7, ?)",
        (db.now_iso(),),
    ).lastrowid


def _columns(conn) -> list[str]:
    return [row["name"] for row in conn.execute("PRAGMA table_info(filter_lists)")]


def test_a_fresh_database_has_both_columns_with_their_defaults(conn):
    list_id = _add_list(conn)

    row = conn.execute("SELECT skipped_by, excluded_count FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
    assert (row["skipped_by"], row["excluded_count"]) == ("{}", 0)


def test_migrate_adds_both_columns_to_an_older_database_and_keeps_its_rows(conn):
    list_id = _add_list(conn)
    conn.execute("ALTER TABLE filter_lists DROP COLUMN skipped_by")
    conn.execute("ALTER TABLE filter_lists DROP COLUMN excluded_count")

    db._migrate(conn)

    row = conn.execute("SELECT * FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
    assert (row["name"], row["skipped_count"], row["skipped_by"], row["excluded_count"]) == ("Ads", 7, "{}", 0)


def test_migrate_is_idempotent_for_the_filter_list_columns(conn):
    db._migrate(conn)
    db._migrate(conn)  # a second run must not raise "duplicate column name"

    assert (_columns(conn).count("skipped_by"), _columns(conn).count("excluded_count")) == (1, 1)
