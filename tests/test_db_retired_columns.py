"""Columns nothing read any more are dropped (internal #360): gone from a fresh
database, dropped from an existing one with its rows kept, and an older
backup that still carries them restores."""
from __future__ import annotations

import backup
import db
import identity


def _columns(conn, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_a_fresh_database_has_none_of_the_retired_columns(conn):
    for table, retired in db.RETIRED_COLUMNS.items():
        assert not set(retired) & _columns(conn, table), table


def test_an_existing_database_drops_them_and_keeps_its_rows(conn):
    now = db.now_iso()
    conn.execute("ALTER TABLE devices ADD COLUMN last_known_ip TEXT")
    conn.execute("ALTER TABLE devices ADD COLUMN youtube_stage TEXT")
    conn.execute("ALTER TABLE schedules ADD COLUMN is_mode INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE interception_runtime ADD COLUMN desired_generation INTEGER NOT NULL DEFAULT 0")
    conn.execute("INSERT INTO devices (mac_address, label, last_known_ip, youtube_stage, created_at) "
                 "VALUES ('aa:bb:cc:00:00:01', 'Tablet', '192.168.1.9', 'curated', ?)", (now,))
    conn.execute("INSERT INTO schedules (name, time_zone, is_mode, created_at) VALUES ('Bedtime', 'UTC', 1, ?)", (now,))
    conn.execute("INSERT INTO interception_runtime (singleton_id, applied_generation) VALUES (1, 7)")
    conn.commit()

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    test_a_fresh_database_has_none_of_the_retired_columns(conn)
    assert conn.execute("SELECT label FROM devices").fetchone()["label"] == "Tablet"
    assert conn.execute("SELECT name FROM schedules").fetchone()["name"] == "Bedtime"
    assert conn.execute("SELECT applied_generation FROM interception_runtime").fetchone()[0] == 7


def test_a_backup_taken_before_the_columns_were_dropped_restores(conn):
    now = db.now_iso()
    data = backup.export_config(conn)
    data["devices"] = [{"id": 4, "mac_address": "aa:bb:cc:00:00:04", "label": "Tablet", "user_id": None,
                        "group_id": None, "ignored": 0, "last_known_ip": None, "last_seen_at": None,
                        "bump_enabled": 0, "bypass_login": 0, "is_authenticated": 1, "quarantined_at": None,
                        "pending_dismissed_at": None, "created_at": now, "youtube_stage": None}]
    data["schedules"] = [{"id": 2, "name": "Bedtime", "time_zone": "UTC", "lockout_all": 0, "is_global": 1,
                          "is_mode": 0, "is_fallback": 0, "created_at": now}]

    backup.restore_config(conn, data)

    assert conn.execute("SELECT label FROM devices WHERE id = 4").fetchone()["label"] == "Tablet"
    assert conn.execute("SELECT name FROM schedules WHERE id = 2").fetchone()["name"] == "Bedtime"


def test_a_binding_no_longer_sets_its_confidence(conn):
    """confidence stays one release for older controllers (see its schema
    comment); this one leaves it at its default."""
    identity.record_binding(conn, "aa:bb:cc:00:00:05", "192.168.1.5", source="snapshot")
    assert conn.execute("SELECT confidence FROM device_bindings").fetchone()[0] == 1.0
