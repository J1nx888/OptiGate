"""common/db.py: users.safesearch, a person's SafeSearch override ('on' / 'off'; NULL inherits the
household switch), exists on a fresh database and is added to an older one with its CHECK."""
from __future__ import annotations

import sqlite3

import pytest

import db


def _add_user(conn) -> int:
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid', 'Kid', 'x', ?)",
        (db.now_iso(),),
    ).lastrowid


def _assert_the_column_works(conn, user_id: int) -> None:
    assert conn.execute("SELECT safesearch FROM users WHERE id = ?", (user_id,)).fetchone()["safesearch"] is None
    conn.execute("UPDATE users SET safesearch = 'on' WHERE id = ?", (user_id,))
    conn.execute("UPDATE users SET safesearch = 'off' WHERE id = ?", (user_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE users SET safesearch = 'maybe' WHERE id = ?", (user_id,))


def test_a_fresh_database_has_users_safesearch_with_its_check(conn):
    _assert_the_column_works(conn, _add_user(conn))


def test_migrate_adds_users_safesearch_to_an_older_database_with_its_check(conn):
    user_id = _add_user(conn)
    conn.execute("ALTER TABLE users DROP COLUMN safesearch")

    db._migrate(conn)

    _assert_the_column_works(conn, user_id)


def test_migrate_is_idempotent_for_users_safesearch(conn):
    db._migrate(conn)
    db._migrate(conn)  # a second run must not raise "duplicate column name"
