"""Migration 2 (internal #534): managed_devices gains safety_scan and
safety_changed_ms. Also on a database that took migration 1 before the
columns were in it: #567's branch made such files before #564 merged."""
from __future__ import annotations

import db

SAFETY_COLUMNS = {"safety_scan", "safety_changed_ms"}
BEFORE_SAFETY = 1


def _columns(conn) -> set[str]:
    return {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}


def _user_version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _phone(conn) -> int:
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, created_at) VALUES ('aa:bb:cc:dd:ee:01', 'Spare phone', ?)",
        (db.now_iso(),),
    ).lastrowid
    conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at) "
        "VALUES (?, 'key', '0.1.79', '2026-11-26T00:00:00Z')",
        (device_id,),
    )
    return device_id


def _drop_safety_columns(conn) -> None:
    conn.execute("ALTER TABLE managed_devices DROP COLUMN safety_changed_ms")
    conn.execute("ALTER TABLE managed_devices DROP COLUMN safety_scan")


def test_a_fresh_database_has_them(conn):
    assert SAFETY_COLUMNS <= _columns(conn)


def test_a_database_at_migration_one_without_them_gains_them_and_keeps_its_phones(conn):
    device_id = _phone(conn)
    _drop_safety_columns(conn)
    conn.execute(f"PRAGMA user_version = {BEFORE_SAFETY}")

    db.init_db(conn)

    assert SAFETY_COLUMNS <= _columns(conn)
    row = conn.execute(
        "SELECT safety_scan, safety_changed_ms FROM managed_devices WHERE device_id = ?", (device_id,),
    ).fetchone()
    assert (row["safety_scan"], row["safety_changed_ms"]) == (0, None)
    assert _user_version(conn) == len(db.MIGRATIONS)


def test_a_database_that_already_has_them_is_left_as_it_is(conn):
    conn.execute("PRAGMA user_version = 1")

    db.init_db(conn)

    assert SAFETY_COLUMNS <= _columns(conn)
    assert _user_version(conn) == len(db.MIGRATIONS)


def test_an_old_database_gets_them_through_both_migrations(conn):
    _drop_safety_columns(conn)
    conn.execute("PRAGMA user_version = 0")

    db.init_db(conn)

    assert SAFETY_COLUMNS <= _columns(conn)
    assert _user_version(conn) == len(db.MIGRATIONS)
