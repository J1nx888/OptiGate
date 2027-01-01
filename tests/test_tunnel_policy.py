"""Protection away from home, slice 3 (internal #214, the internal design notes):
what the tunnel forwards for each peer (controller/tunnel_policy.py),
classified exactly as the device's LAN addresses are."""
from __future__ import annotations

import base64
from datetime import datetime, timezone

import db
import interception_off
import tunnel
from tunnel_policy import ALLOWED, BLOCKED, BUMP, TunnelPolicy

# Monday 2026-08-31 22:00 UTC -- inside a "mon 21:00-06:00" window.
_DURING_LOCKOUT = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
_OUTSIDE_LOCKOUT = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)


def _peer(conn, n=1, **columns) -> int:
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    names = ["mac_address", "created_at", *columns]
    values = [f"aa:bb:cc:dd:ee:{n:02x}", db.now_iso(), *columns.values()]
    device_id = conn.execute(
        f"INSERT INTO devices ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})", values
    ).lastrowid
    tunnel.create_peer(conn, device_id, base64.b64encode(bytes([n]) * 32).decode())
    return device_id


def _policy(conn, device_id) -> str:
    return conn.execute("SELECT policy FROM tunnel_peers WHERE device_id = ?", (device_id,)).fetchone()["policy"]


def _sync(conn, now=_OUTSIDE_LOCKOUT) -> None:
    TunnelPolicy().sync(conn, now)


def _lockout(conn) -> None:
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) VALUES ('Bedtime', 'UTC', 1, 1, ?)",
        (db.now_iso(),),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, 'mon', '21:00', '06:00')",
        (schedule_id,),
    )


def test_a_new_peer_forwards_nothing_until_the_controller_has_classified_it(conn):
    device_id = _peer(conn, is_authenticated=1)

    assert _policy(conn, device_id) == BLOCKED


def test_an_authenticated_device_is_allowed_and_a_bump_device_goes_through_the_proxy(conn):
    plain = _peer(conn, 1, is_authenticated=1)
    bumped = _peer(conn, 2, is_authenticated=1, bump_enabled=1)

    _sync(conn)

    assert _policy(conn, plain) == ALLOWED
    assert _policy(conn, bumped) == BUMP


def test_a_device_that_has_not_logged_in_or_is_quarantined_is_blocked(conn):
    preauth = _peer(conn, 1, is_authenticated=0)
    quarantined = _peer(conn, 2, is_authenticated=1, quarantined_at=db.now_iso())

    _sync(conn)

    assert _policy(conn, preauth) == BLOCKED
    assert _policy(conn, quarantined) == BLOCKED


def test_a_device_made_ignored_after_it_got_a_tunnel_is_blocked_not_opened(conn):
    device_id = _peer(conn, is_authenticated=1)
    conn.execute("UPDATE devices SET ignored = 1 WHERE id = ?", (device_id,))

    _sync(conn)

    assert _policy(conn, device_id) == BLOCKED


def test_a_lockout_schedule_blocks_the_tunnel_only_while_it_runs(conn):
    device_id = _peer(conn, is_authenticated=1, bump_enabled=1)
    _lockout(conn)

    _sync(conn, _DURING_LOCKOUT)
    assert _policy(conn, device_id) == BLOCKED

    _sync(conn, _OUTSIDE_LOCKOUT)
    assert _policy(conn, device_id) == BUMP


def test_a_whole_house_pause_blocks_the_tunnel(conn):
    device_id = _peer(conn, is_authenticated=1)
    db.set_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, db.now_iso())

    _sync(conn)

    assert _policy(conn, device_id) == BLOCKED


def test_with_interception_off_a_bump_device_goes_direct_and_blocks_stay(conn):
    bumped = _peer(conn, 1, is_authenticated=1, bump_enabled=1)
    preauth = _peer(conn, 2, is_authenticated=0)
    interception_off.turn_off(conn, "until_on", by="admin", client_ip="192.168.1.200")

    TunnelPolicy().sync(conn)

    assert _policy(conn, bumped) == ALLOWED
    assert _policy(conn, preauth) == BLOCKED


def test_an_unchanged_policy_is_not_written_again(conn):
    device_id = _peer(conn, is_authenticated=1)
    _sync(conn)
    conn.execute("CREATE TEMP TRIGGER no_writes BEFORE UPDATE ON tunnel_peers BEGIN SELECT RAISE(ABORT, 'written'); END")

    _sync(conn)

    assert _policy(conn, device_id) == ALLOWED


def test_an_older_database_gains_the_column_blocked_by_default(conn):
    conn.execute("DROP TABLE tunnel_peers")
    conn.execute(
        "CREATE TABLE tunnel_peers (id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL UNIQUE, "
        "address TEXT NOT NULL UNIQUE, public_key TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (1, '10.214.0.2', 'k', 'x')")

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    assert conn.execute("SELECT policy FROM tunnel_peers").fetchone()["policy"] == BLOCKED
