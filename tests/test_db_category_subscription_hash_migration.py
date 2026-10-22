"""common/db.py's _migrate(): adds categories.last_subscription_hash to
a database that predates the column, the same idempotent
PRAGMA-table_info-then-ALTER-TABLE pattern _migrate() already uses for
every other additive column (see e.g. device_bindings.hostname). The
column lets fetch_and_sync_category() compare against the previous
fetch's content instead of unconditionally rewriting every
category_domains row.
"""
from __future__ import annotations

import db


def _drop_last_subscription_hash_column(conn) -> None:
    """Simulates a pre-migration database: recreates categories exactly
    as it looked before the column existed, preserving any rows already
    inserted via the normal (post-migration) schema.

    `foreign_keys=OFF` + `legacy_alter_table=ON` around the rename:
    with foreign key support on (this project's normal connection state,
    see db.py), SQLite's `ALTER TABLE ... RENAME TO` rewrites every OTHER
    table's stored FK definition that points at the renamed table (here,
    category_overrides/category_domains/category_users/category_groups/
    category_devices/schedule_categories all reference categories(id))
    to keep referential integrity intact -- `legacy_alter_table` alone
    does NOT suppress this once foreign keys are enabled, confirmed
    directly against this project's sqlite3 build. Left un-toggled, any
    later statement against one of those tables (e.g. common/db.py's
    _migrate() now runs `DELETE FROM category_overrides` as part of the
    2026-09-18 category_overrides->adguard_allowlist port) fails with
    `no such table: main.categories_new`, since that table was already
    dropped by the time this helper returns -- confirmed live the first
    time this test ran after that migration was added. Toggling both
    pragmas off for just this rename avoids corrupting those FK
    definitions in the first place, matching what a real one-time schema
    change would look like rather than this test's own simulation
    artifact."""
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        conn.execute("ALTER TABLE categories RENAME TO categories_new")
        conn.execute(
            """
            CREATE TABLE categories (
                id               INTEGER PRIMARY KEY,
                name             TEXT UNIQUE NOT NULL,
                subscription_url TEXT,
                last_synced_at   TEXT,
                is_global        INTEGER NOT NULL DEFAULT 0,
                created_at       TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO categories (id, name, subscription_url, last_synced_at, is_global, created_at) "
            "SELECT id, name, subscription_url, last_synced_at, is_global, created_at FROM categories_new"
        )
        conn.execute("DROP TABLE categories_new")
        conn.commit()
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def test_fresh_database_already_has_the_last_subscription_hash_column(conn):
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(categories)")}
    assert "last_subscription_hash" in columns


def test_migrate_adds_last_subscription_hash_to_a_pre_existing_database_without_losing_data(conn):
    conn.execute(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, 0, ?)",
        ("Gambling", "https://example.invalid/gambling.txt", db.now_iso()),
    )
    conn.commit()
    _drop_last_subscription_hash_column(conn)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(categories)")}
    assert "last_subscription_hash" not in columns

    db._migrate(conn)

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(categories)")}
    assert "last_subscription_hash" in columns
    row = conn.execute("SELECT * FROM categories WHERE name = 'Gambling'").fetchone()
    assert row["subscription_url"] == "https://example.invalid/gambling.txt", "pre-existing row must survive the migration"
    assert row["last_subscription_hash"] is None


def test_migrate_is_idempotent_across_repeated_calls(conn):
    _drop_last_subscription_hash_column(conn)

    db._migrate(conn)
    db._migrate(conn)  # a second time, e.g. every container startup -- must not error

    columns = [row["name"] for row in conn.execute("PRAGMA table_info(categories)")]
    assert columns.count("last_subscription_hash") == 1
