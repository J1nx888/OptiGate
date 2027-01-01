"""A deleted child's or device's id is never given to a new one: the Report
and the watch history keep the old id, with no foreign key to clear it."""
from __future__ import annotations

import pytest

import backup
import db

BEFORE_IDS_NOT_REUSED = 12
USER_SQL = "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)"
DEVICE_SQL = "INSERT INTO devices (mac_address, created_at) VALUES (?, ?)"


def _user(conn, name: str) -> int:
    return conn.execute(USER_SQL, (name, name, db.now_iso())).lastrowid


def _device(conn, mac: str) -> int:
    return conn.execute(DEVICE_SQL, (mac, db.now_iso())).lastrowid


def _logged(conn, user_id: int, device_id: int) -> None:
    conn.execute(
        "INSERT INTO access_log (ts, user_id, device_id, username, domain, allowed) VALUES (?, ?, ?, 'ava', 'a.example', 1)",
        (db.now_iso(), user_id, device_id),
    )


def _as_before(conn) -> None:
    """The two tables as a database at the number before has them."""
    conn.execute("PRAGMA foreign_keys=OFF")
    for table in ("users", "devices"):
        db.TableRebuild(table, db.table_create_sql(table).replace(" AUTOINCREMENT", "")).apply(conn)
    conn.execute("DELETE FROM sqlite_sequence")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA user_version = {BEFORE_IDS_NOT_REUSED}")


def _makes_history_and_forgets_its_owners(conn) -> tuple[int, int]:
    user, device = _user(conn, "ava"), _device(conn, "02:00:00:00:00:01")
    _logged(conn, user, device)
    conn.execute("DELETE FROM users WHERE id = ?", (user,))
    conn.execute("DELETE FROM devices WHERE id = ?", (device,))
    return user, device


def test_a_new_child_and_device_never_get_a_deleted_ones_id(conn):
    old_user, old_device = _makes_history_and_forgets_its_owners(conn)

    assert _user(conn, "ben") > old_user
    assert _device(conn, "02:00:00:00:00:02") > old_device


def test_an_existing_database_skips_the_ids_its_history_still_names(conn):
    _as_before(conn)
    old_user, old_device = _makes_history_and_forgets_its_owners(conn)

    db.init_db(conn)

    assert _user(conn, "ben") > old_user
    assert _device(conn, "02:00:00:00:00:02") > old_device


def test_an_existing_database_keeps_its_rows_and_what_hangs_from_them(conn):
    _as_before(conn)
    user, device = _user(conn, "ava"), _device(conn, "02:00:00:00:00:01")
    conn.execute("UPDATE devices SET user_id = ?, label = 'Tablet' WHERE id = ?", (user, device))
    domain = conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES ('a\\.example', 'bump', ?)",
                          (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user, domain))
    conn.execute("INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (device, domain))

    db.init_db(conn)

    assert dict(conn.execute("SELECT id, user_id, label FROM devices").fetchone()) == {
        "id": device, "user_id": user, "label": "Tablet"}
    assert conn.execute("SELECT COUNT(*) FROM user_domains").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM device_domains").fetchone()[0] == 1
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'idx_devices_user'").fetchone()
    conn.execute("DELETE FROM users WHERE id = ?", (user,))
    assert conn.execute("SELECT COUNT(*) FROM user_domains").fetchone()[0] == 0, "the cascade still works"
    assert conn.execute("SELECT user_id FROM devices").fetchone()[0] is None


@pytest.mark.parametrize("restores", [1, 2], ids=["once", "twice"])
def test_a_restore_keeps_the_ids_and_the_ones_already_used(conn, restores):
    kept = _user(conn, "ava")
    data = backup.export_config(conn)
    later = _user(conn, "ben")

    for _ in range(restores):
        backup.restore_config(conn, data)

    assert [row["id"] for row in conn.execute("SELECT id FROM users")] == [kept]
    assert _user(conn, "cleo") > later
