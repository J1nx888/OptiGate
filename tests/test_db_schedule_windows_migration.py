"""common/db.py's _migrate(): a database from before internal #29 keeps each
schedule's one window in the schedules row itself. Migrating moves it
into schedule_windows and drops the old columns, without touching any of
the schedule's child rows (a table rebuild would have cascade-deleted
them under foreign_keys=ON)."""
from __future__ import annotations

import db


def _old_database(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    conn = db.get_conn()
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE schedules (
            id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
            days_of_week TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
            time_zone TEXT NOT NULL, lockout_all INTEGER NOT NULL DEFAULT 0,
            is_global INTEGER NOT NULL DEFAULT 0, is_mode INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL);
        CREATE TABLE schedule_users (
            id INTEGER PRIMARY KEY,
            schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            UNIQUE(schedule_id, user_id));
        INSERT INTO users (id, username, display_name, password_hash, created_at) VALUES (1, 'kid', 'Kid', 'x', 'x');
        INSERT INTO schedules (id, name, days_of_week, start_time, end_time, time_zone, lockout_all, created_at)
            VALUES (1, 'Bedtime', 'mon,tue', '21:00', '06:00', 'America/Chicago', 1, 'x'),
                   (2, 'School', 'mon,tue,wed,thu,fri', '08:00', '15:00', 'America/Chicago', 0, 'x');
        INSERT INTO schedule_users (schedule_id, user_id) VALUES (1, 1), (2, 1);
        """
    )
    return conn


def test_migration_moves_each_window_and_keeps_child_rows(monkeypatch, tmp_path):
    conn = _old_database(monkeypatch, tmp_path)
    db.init_db(conn)

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
    assert not columns & {"days_of_week", "start_time", "end_time"}
    windows = [
        tuple(row) for row in conn.execute(
            "SELECT schedule_id, days_of_week, start_time, end_time FROM schedule_windows ORDER BY schedule_id"
        )
    ]
    assert windows == [(1, "mon,tue", "21:00", "06:00"), (2, "mon,tue,wed,thu,fri", "08:00", "15:00")]
    assert conn.execute("SELECT COUNT(*) FROM schedule_users").fetchone()[0] == 2
    row = conn.execute("SELECT * FROM schedules WHERE id = 1").fetchone()
    assert (row["name"], row["time_zone"], row["lockout_all"]) == ("Bedtime", "America/Chicago", 1)


def test_migration_runs_once(monkeypatch, tmp_path):
    conn = _old_database(monkeypatch, tmp_path)
    db.init_db(conn)
    db.init_db(conn)
    assert conn.execute("SELECT COUNT(*) FROM schedule_windows").fetchone()[0] == 2


def test_fresh_database_has_windows_table_and_no_window_columns(conn):
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
    assert not columns & {"days_of_week", "start_time", "end_time"}
    assert conn.execute("SELECT COUNT(*) FROM schedule_windows").fetchone()[0] == 0



def test_migration_adds_groups_bypass_login(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old_groups.db")
    conn = db.get_conn()
    conn.executescript(
        "CREATE TABLE groups (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, "
        "ignored INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);"
        "INSERT INTO groups (name, created_at) VALUES ('Kids', 'x');"
    )
    db.init_db(conn)
    row = conn.execute("SELECT * FROM groups WHERE name = 'Kids'").fetchone()
    assert row["bypass_login"] == 0
