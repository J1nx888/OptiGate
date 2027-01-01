"""common/db.py's init_db_once(): the controller's background tasks skip a
schema setup this process already did (production, 2026-10-02: a dozen
simultaneous init_db() runs at every controller start left the last ones
waiting past busy_timeout -- "database is locked")."""
from __future__ import annotations

import sqlite3

import db


def _count_init_runs(monkeypatch) -> list[int]:
    runs: list[int] = []
    real = db._apply_migrations

    def counting(conn):
        runs.append(1)
        real(conn)

    monkeypatch.setattr(db, "_apply_migrations", counting)
    return runs


def _plain(path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row  # as db.get_conn() sets it
    return connection


def test_skips_a_database_this_process_already_set_up(conn, monkeypatch):
    runs = _count_init_runs(monkeypatch)
    other = db.get_conn()  # another task's own connection to the same file
    try:
        db.init_db_once(other)
        db.init_db_once(other)
    finally:
        other.close()
    assert runs == [], "the conn fixture already ran init_db() on this file"


def test_runs_again_when_the_schema_changed(conn, monkeypatch):
    conn.execute("CREATE TABLE someone_elses_change (x INTEGER)")
    runs = _count_init_runs(monkeypatch)
    db.init_db_once(conn)
    assert runs == [1]
    db.init_db_once(conn)
    assert runs == [1], "set up again once, then remembered"


def test_runs_for_a_file_it_has_not_seen(tmp_path, monkeypatch):
    runs = _count_init_runs(monkeypatch)
    fresh = _plain(tmp_path / "fresh.db")
    try:
        db.init_db_once(fresh)
        assert runs == [1]
        assert fresh.execute("SELECT name FROM sqlite_master WHERE name = 'devices'").fetchone()
    finally:
        fresh.close()


def test_an_in_memory_database_is_always_set_up(monkeypatch):
    runs = _count_init_runs(monkeypatch)
    mem = _plain(":memory:")
    try:
        db.init_db_once(mem)
        db.init_db_once(mem)
    finally:
        mem.close()
    assert runs == [1, 1]
