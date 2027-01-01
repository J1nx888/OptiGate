"""Migration 9: schedules gain app_mode, what a schedule's phone apps mean
(internal #718). tests/test_screen_time.py covers what the phones do with it."""
from __future__ import annotations

import sqlite3

import pytest

import db

CREATED = "2026-01-01T00:00:00Z"


def _columns(connection) -> set[str]:
    return {row["name"] for row in connection.execute("PRAGMA table_info(schedules)")}


def test_an_existing_database_gains_it_as_pause_and_keeps_its_schedules(conn):
    conn.execute("INSERT INTO schedules (name, time_zone, created_at) VALUES ('School', 'UTC', ?)", (CREATED,))
    conn.execute("ALTER TABLE schedules DROP COLUMN app_mode")
    conn.execute("PRAGMA user_version = 8")

    db.init_db(conn)

    assert "app_mode" in _columns(conn)
    assert [tuple(row) for row in conn.execute("SELECT name, app_mode FROM schedules")] == [("School", "pause")]


def test_only_pause_and_only_are_kept(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO schedules (name, time_zone, created_at, app_mode) VALUES ('X', 'UTC', ?, 'some')",
                     (CREATED,))
