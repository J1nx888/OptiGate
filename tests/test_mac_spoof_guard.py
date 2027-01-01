"""internal #39: a copy of an Ignore/Bypass device's MAC on a second machine
must not inherit that device's unfiltered access. common/identity.py
holds the move; controller/move_verifier.py decides between a genuine
move and spoofing; policy_state/desired_state quarantine a spoofing IP."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import db
import identity
import move_verifier
from desired_state import db_backed_desired_state
from ipc_client import Target
from policy_state import compute_desired_policy

MAC = "aa:bb:cc:dd:ee:10"
OLD_IP = "192.168.1.20"
NEW_IP = "192.168.1.66"
GATEWAY = Target(ip="192.168.1.1", mac="aa:bb:cc:dd:ee:00")
T0 = datetime(2026, 9, 27, 12, 0, 0, tzinfo=timezone.utc)


class SilentProbe:
    def confirmed_now(self, ip, mac):
        return False

    def answers_echo(self, ip):
        return False


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _bind(conn, mac, ip, at, confirmed=True):
    identity.record_binding(conn, mac, ip, source="rtnetlink", seen_at=_iso(at), confirmed=confirmed)


def _privileged_device(conn, **flags):
    """MAC bound at OLD_IP, then marked Ignore (or bypass_login)."""
    _bind(conn, MAC, OLD_IP, T0)
    sets = ", ".join(f"{k} = {v}" for k, v in (flags or {"ignored": 1}).items())
    conn.execute(f"UPDATE devices SET {sets} WHERE mac_address = ?", (MAC,))
    conn.commit()


def _active_ips(conn, mac=MAC):
    return [r[0] for r in conn.execute(
        "SELECT ipv4_address FROM device_bindings WHERE mac_address = ? AND active = 1", (mac,))]


def test_an_ignored_devices_move_is_held_not_applied(conn):
    _privileged_device(conn)
    _bind(conn, MAC, NEW_IP, T0 + timedelta(seconds=5))

    assert _active_ips(conn) == [OLD_IP]
    check = conn.execute("SELECT * FROM binding_move_checks").fetchone()
    assert (check["old_ipv4"], check["new_ipv4"]) == (OLD_IP, NEW_IP)


def test_a_bypass_login_devices_move_is_held_too(conn):
    _privileged_device(conn, bypass_login=1)
    _bind(conn, MAC, NEW_IP, T0 + timedelta(seconds=5))
    assert _active_ips(conn) == [OLD_IP]


def test_an_ordinary_devices_move_is_applied_immediately(conn):
    _bind(conn, MAC, OLD_IP, T0)
    _bind(conn, MAC, NEW_IP, T0 + timedelta(seconds=5))
    assert _active_ips(conn) == [NEW_IP]
    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0


def test_verifier_waits_then_nudges_both_addresses(conn):
    _privileged_device(conn)
    _bind(conn, MAC, NEW_IP, T0)
    nudged = []

    move_verifier.check_once(conn, now=T0 + timedelta(seconds=30), nudge=nudged.append, probe=SilentProbe())
    assert nudged == []  # the old entry may still look REACHABLE this soon
    move_verifier.check_once(conn, now=T0 + timedelta(seconds=61), nudge=nudged.append, probe=SilentProbe())
    assert nudged == [OLD_IP, NEW_IP]


def test_old_address_answering_after_the_nudge_quarantines_the_new_one(conn):
    _privileged_device(conn)
    _bind(conn, MAC, NEW_IP, T0)
    move_verifier.check_once(conn, now=T0 + timedelta(seconds=61), nudge=lambda ip: None, probe=SilentProbe())
    _bind(conn, MAC, OLD_IP, T0 + timedelta(seconds=63))  # the real device answers

    move_verifier.check_once(conn, now=T0 + timedelta(seconds=75), nudge=lambda ip: None, probe=SilentProbe())

    assert _active_ips(conn) == [OLD_IP]
    q = conn.execute("SELECT * FROM spoof_quarantine").fetchone()
    assert (q["ipv4_address"], q["mac_address"]) == (NEW_IP, MAC)
    event = conn.execute("SELECT severity, message FROM system_events WHERE source = 'mac_spoof'").fetchone()
    assert event["severity"] == "error" and NEW_IP in event["message"]
    policy = compute_desired_policy(conn)
    assert NEW_IP in policy["quarantine"]
    assert all(NEW_IP not in ips for name, ips in policy.items() if name != "quarantine")
    targets = db_backed_desired_state(conn, GATEWAY).targets
    assert Target(ip=NEW_IP, mac=MAC) in targets


def test_an_old_address_confirmed_when_nudged_counts_though_the_entry_expires_before_the_answer(conn):
    """The nudge sends no ARP for a REACHABLE entry, and nothing else confirms it in time. The copy
    used to pass as a genuine move."""
    class ConfirmedProbe(SilentProbe):
        def confirmed_now(self, ip, mac):
            return ip == OLD_IP

    _privileged_device(conn)
    _bind(conn, MAC, NEW_IP, T0)
    move_verifier.check_once(conn, now=T0 + timedelta(seconds=61), nudge=lambda ip: None, probe=ConfirmedProbe())

    move_verifier.check_once(conn, now=T0 + timedelta(seconds=75), nudge=lambda ip: None, probe=SilentProbe())

    assert _active_ips(conn) == [OLD_IP]
    assert conn.execute("SELECT ipv4_address FROM spoof_quarantine").fetchone()[0] == NEW_IP


def test_an_old_address_that_stays_silent_means_a_genuine_move(conn):
    _privileged_device(conn)
    _bind(conn, MAC, NEW_IP, T0)
    move_verifier.check_once(conn, now=T0 + timedelta(seconds=61), nudge=lambda ip: None, probe=SilentProbe())
    # A STALE (unconfirmed) sighting of the old entry doesn't count as live.
    _bind(conn, MAC, OLD_IP, T0 + timedelta(seconds=63), confirmed=False)

    move_verifier.check_once(conn, now=T0 + timedelta(seconds=75), nudge=lambda ip: None, probe=SilentProbe())

    assert _active_ips(conn) == [NEW_IP]
    assert conn.execute("SELECT COUNT(*) FROM spoof_quarantine").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0


def test_the_copied_mac_is_never_bound_to_a_quarantined_address(conn):
    _privileged_device(conn)
    conn.execute(
        "INSERT INTO spoof_quarantine VALUES (?, ?, NULL, ?, ?)", (NEW_IP, MAC, _iso(T0), _iso(T0))
    )
    _bind(conn, MAC, NEW_IP, T0 + timedelta(seconds=90))
    assert _active_ips(conn) == [OLD_IP]
    seen = conn.execute("SELECT last_seen_at FROM spoof_quarantine").fetchone()[0]
    assert seen == _iso(T0 + timedelta(seconds=90))


def test_a_different_mac_taking_the_address_clears_its_quarantine(conn):
    conn.execute(
        "INSERT INTO spoof_quarantine VALUES (?, ?, NULL, ?, ?)", (NEW_IP, MAC, _iso(T0), _iso(T0))
    )
    _bind(conn, "aa:bb:cc:dd:ee:77", NEW_IP, T0 + timedelta(seconds=5))
    assert conn.execute("SELECT COUNT(*) FROM spoof_quarantine").fetchone()[0] == 0
    assert _active_ips(conn, "aa:bb:cc:dd:ee:77") == [NEW_IP]


def test_last_confirmed_at_ignores_unconfirmed_sightings(conn):
    _bind(conn, MAC, OLD_IP, T0)
    _bind(conn, MAC, OLD_IP, T0 + timedelta(seconds=30), confirmed=False)
    row = conn.execute("SELECT last_seen_at, last_confirmed_at FROM device_bindings").fetchone()
    assert row["last_confirmed_at"] == _iso(T0)
    assert row["last_seen_at"] == _iso(T0 + timedelta(seconds=30))


def test_migration_adds_last_confirmed_at_to_an_older_database(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(device_bindings)")}
    assert "last_confirmed_at" in cols
    db.init_db(conn)  # idempotent



def test_a_skip_login_groups_devices_moves_are_held_too(conn):
    conn.execute("INSERT INTO groups (name, bypass_login, created_at) VALUES ('Ads only', 1, datetime('now'))")
    group_id = conn.execute("SELECT id FROM groups WHERE name = 'Ads only'").fetchone()["id"]
    _privileged_device(conn, group_id=group_id)
    _bind(conn, MAC, NEW_IP, T0 + timedelta(seconds=5))
    assert _active_ips(conn) == [OLD_IP]
