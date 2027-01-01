"""common/db.py: categories.service_id and categories.service_enabled (a blocked service's category), their unique
index, and the service_catalog table exist on a fresh database and are added to an older one."""
from __future__ import annotations

import sqlite3

import pytest

import db


def _add_category(conn, name: str, service_id: str | None = None) -> int:
    return conn.execute(
        "INSERT INTO categories (name, service_id, created_at) VALUES (?, ?, ?)", (name, service_id, db.now_iso()),
    ).lastrowid


_OLDER_COLUMNS = (
    "id, name, subscription_url, last_synced_at, is_global, created_at, last_subscription_hash, domains_version"
)


def _make_older(conn) -> None:
    """Recreates categories as it was before blocked services, keeping its rows. Foreign keys and the modern
    rename are off for the swap, so the tables that reference categories keep pointing at it (see
    test_db_category_subscription_hash_migration.py)."""
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        conn.execute("ALTER TABLE categories RENAME TO categories_new")
        conn.execute(
            "CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, subscription_url TEXT, "
            "last_synced_at TEXT, is_global INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, "
            "last_subscription_hash TEXT, domains_version INTEGER NOT NULL DEFAULT 0)"
        )
        conn.execute(f"INSERT INTO categories ({_OLDER_COLUMNS}) SELECT {_OLDER_COLUMNS} FROM categories_new")
        conn.execute("DROP TABLE categories_new")
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def _columns(conn) -> list[str]:
    return [row["name"] for row in conn.execute("PRAGMA table_info(categories)")]


def _indexes(conn) -> list[str]:
    return [row["name"] for row in conn.execute("PRAGMA index_list(categories)")]


def test_a_fresh_database_has_both_columns_the_index_and_the_table(conn):
    category_id = _add_category(conn, "Games")

    row = conn.execute("SELECT service_id, service_enabled FROM categories WHERE id = ?", (category_id,)).fetchone()
    assert (row["service_id"], row["service_enabled"]) == (None, 1)
    assert "idx_categories_service" in _indexes(conn)
    assert conn.execute("SELECT COUNT(*) FROM service_catalog").fetchone()[0] == 0


def test_migrate_adds_both_columns_and_the_index_to_an_older_database_and_keeps_its_rows(conn):
    category_id = _add_category(conn, "Games")
    _make_older(conn)
    assert "service_id" not in _columns(conn)

    db._migrate(conn)

    row = conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()
    assert (row["name"], row["service_id"], row["service_enabled"]) == ("Games", None, 1)
    assert "idx_categories_service" in _indexes(conn)


def test_migrate_is_idempotent_for_the_service_columns(conn):
    db._migrate(conn)
    db._migrate(conn)  # a second run must not raise "duplicate column name"

    assert (_columns(conn).count("service_id"), _columns(conn).count("service_enabled")) == (1, 1)


def test_ordinary_categories_share_the_null_service_id_but_a_service_has_one_category(conn):
    _add_category(conn, "Games")
    _add_category(conn, "News")
    _add_category(conn, "Reddit", "reddit")

    with pytest.raises(sqlite3.IntegrityError):
        _add_category(conn, "Reddit (service)", "reddit")
