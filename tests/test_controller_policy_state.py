"""controller/policy_state.py: computing + persisting the DesiredPolicy
JSON blob that phase3/nftables-manager reads directly from the shared
DB."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import db
import identity
from policy_state import compute_desired_policy, write_desired_policy


def _add_device(
    conn, mac_address, ignored=0, quarantined_at=None, is_authenticated=1, bump_enabled=0, bypass_login=0
):
    conn.execute(
        "INSERT INTO devices "
        "(mac_address, ignored, quarantined_at, is_authenticated, bump_enabled, bypass_login, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (mac_address, ignored, quarantined_at, is_authenticated, bump_enabled, bypass_login, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM devices WHERE mac_address = ?", (mac_address,)).fetchone()


def _bind(conn, mac_address, ip):
    identity.record_binding(conn, mac_address, ip, source="rtnetlink")


def test_empty_db_yields_all_empty_sets(conn):
    policy = compute_desired_policy(conn)
    assert policy == {
        "authenticated": [],
        "unauthenticated": [],
        "bypass": [],
        "quarantine": [],
        "bump": [],
        "pin_enforce": [],
        # The allow-list's starting entries (internal #134 phase 2).
        "pin_expected": sorted(cidr for cidr, _ in db.DNS_PIN_EXPECTED_SEED),
        "tunnel_pin": [],
    }


def test_authenticated_device_goes_in_authenticated_set(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["authenticated"] == ["192.168.1.21"]
    assert policy["unauthenticated"] == []
    assert policy["bump"] == []


def test_unauthenticated_device_goes_in_unauthenticated_set(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=0)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["unauthenticated"] == ["192.168.1.21"]


def test_bypass_login_device_lands_in_authenticated_set_end_to_end(conn):
    """This query must actually SELECT bypass_login, not just have
    classify_device() honor it in theory -- full pipeline proof, not
    just the pure classify_device() unit test."""
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=0, bypass_login=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["authenticated"] == ["192.168.1.21"]
    assert policy["unauthenticated"] == []


def test_ignored_device_goes_in_bypass_set_even_if_unauthenticated(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", ignored=1, is_authenticated=0)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["bypass"] == ["192.168.1.21"]
    assert policy["unauthenticated"] == []


def test_device_in_an_ignored_group_goes_in_bypass_set(conn):
    """Full pipeline proof that the query's LEFT JOIN + group_ignored
    plumbing actually reaches classify_device(), not just the pure unit
    test in test_policy_class.py."""
    conn.execute("INSERT INTO groups (name, ignored, created_at) VALUES ('IoT', 1, ?)", (db.now_iso(),))
    conn.commit()
    group_id = conn.execute("SELECT id FROM groups WHERE name = 'IoT'").fetchone()["id"]
    conn.execute(
        "INSERT INTO devices (mac_address, group_id, ignored, is_authenticated, created_at) "
        "VALUES (?, ?, 0, 0, ?)",
        ("aa:bb:cc:dd:ee:01", group_id, db.now_iso()),
    )
    conn.commit()
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")

    policy = compute_desired_policy(conn)

    assert policy["bypass"] == ["192.168.1.21"]
    assert policy["unauthenticated"] == []


def test_bump_enabled_device_in_an_ignored_group_is_excluded_from_bump(conn):
    conn.execute("INSERT INTO groups (name, ignored, created_at) VALUES ('IoT', 1, ?)", (db.now_iso(),))
    conn.commit()
    group_id = conn.execute("SELECT id FROM groups WHERE name = 'IoT'").fetchone()["id"]
    conn.execute(
        "INSERT INTO devices (mac_address, group_id, ignored, is_authenticated, bump_enabled, created_at) "
        "VALUES (?, ?, 0, 1, 1, ?)",
        ("aa:bb:cc:dd:ee:01", group_id, db.now_iso()),
    )
    conn.commit()
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")

    policy = compute_desired_policy(conn)

    assert policy["bump"] == []
    assert policy["bypass"] == ["192.168.1.21"]


def test_quarantined_device_goes_in_quarantine_set(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", quarantined_at="2026-08-29T00:00:00Z")
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["quarantine"] == ["192.168.1.21"]


def test_bump_enabled_authenticated_device_is_in_both_authenticated_and_bump(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1, bump_enabled=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["authenticated"] == ["192.168.1.21"]
    assert policy["bump"] == ["192.168.1.21"]


def test_bump_enabled_but_unauthenticated_device_is_excluded_from_bump(conn):
    # Hasn't logged in yet -- no DNS-tier access at all, so it can't be
    # bump-eligible either, regardless of the admin's bump_enabled flag.
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=0, bump_enabled=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["unauthenticated"] == ["192.168.1.21"]
    assert policy["bump"] == []


def test_bump_enabled_but_ignored_device_is_excluded_from_bump(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", ignored=1, bump_enabled=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn)
    assert policy["bypass"] == ["192.168.1.21"]
    assert policy["bump"] == []


def test_brand_new_mac_with_no_pre_existing_devices_row_lands_in_unauthenticated(conn):
    """A MAC with NO devices row created ahead of time (unlike every
    other test in this file, which pre-creates one via _add_device)
    must still end up gated in the unauthenticated_v4 set on its very
    first observation, since identity.record_binding() auto-creates a
    PREAUTH devices row for it -- not silently excluded from every set
    the way a device_id = NULL binding would be."""
    identity.record_binding(conn, "aa:bb:cc:dd:ee:99", "192.168.1.99", source="rtnetlink")
    policy = compute_desired_policy(conn)
    assert policy["unauthenticated"] == ["192.168.1.99"]
    assert policy["authenticated"] == []
    assert policy["bypass"] == []


def test_deleting_a_device_lands_its_orphaned_binding_in_unauthenticated_not_nowhere(conn):
    """Deleting a device row must not make its still-active binding
    vanish from every set -- device_bindings.device_id goes NULL (ON
    DELETE SET NULL), and dropping it entirely would function as an
    unconditional bypass (no set membership means no nftables rule
    restricts it at all). It must instead fall back to the same safe
    PREAUTH/unauthenticated treatment a genuinely-new device gets."""
    device = _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    conn.execute("DELETE FROM devices WHERE id = ?", (device["id"],))
    conn.commit()

    policy = compute_desired_policy(conn)

    assert policy["unauthenticated"] == ["192.168.1.21"]
    assert policy["authenticated"] == []
    assert policy["bypass"] == []
    assert policy["quarantine"] == []
    assert policy["bump"] == []


def test_deleting_a_bump_enabled_device_does_not_leave_it_bump_eligible(conn):
    """A deleted device's orphaned binding must never land in the bump
    set -- bump_eligible() already requires AUTHENTICATED, which an
    orphaned (device_id NULL) row can never be, but this pins the
    specific case where the device was bump_enabled right before
    deletion, guarding against a future regression that special-cases
    bump_enabled ahead of the AUTHENTICATED check."""
    device = _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1, bump_enabled=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    conn.execute("DELETE FROM devices WHERE id = ?", (device["id"],))
    conn.commit()

    policy = compute_desired_policy(conn)

    assert policy["bump"] == []
    assert policy["unauthenticated"] == ["192.168.1.21"]


def test_orphaned_binding_still_goes_to_quarantine_under_a_global_lockout_schedule(conn):
    """A deleted device has no id/user_id/group_id for a targeted
    schedule to match, but a lockout_all is_global=1 schedule applies to
    everyone regardless -- see matching.schedule_applies_to_target's own
    is_global short-circuit. Confirms the quarantine overlay still
    reaches a fully-NULL device row rather than raising or silently
    skipping it."""
    _add_lockout_schedule(conn)
    device = _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    conn.execute("DELETE FROM devices WHERE id = ?", (device["id"],))
    conn.commit()

    policy = compute_desired_policy(conn, now=_DURING_LOCKOUT)

    assert policy["quarantine"] == ["192.168.1.21"]
    assert policy["unauthenticated"] == []


def test_device_with_no_binding_is_excluded_from_every_set(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    policy = compute_desired_policy(conn)
    assert all(ips == [] for name, ips in policy.items() if name != "pin_expected")


def test_output_is_sorted(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    _add_device(conn, "aa:bb:cc:dd:ee:02")
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.30")
    _bind(conn, "aa:bb:cc:dd:ee:02", "192.168.1.10")
    policy = compute_desired_policy(conn)
    assert policy["authenticated"] == ["192.168.1.10", "192.168.1.30"]


def test_write_desired_policy_persists_and_upserts(conn):
    policy1 = {"authenticated": ["192.168.1.21"], "unauthenticated": [], "bypass": [], "quarantine": []}
    write_desired_policy(conn, policy1)
    row = conn.execute(
        "SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1"
    ).fetchone()
    assert json.loads(row["desired_policy_json"]) == policy1

    policy2 = {"authenticated": [], "unauthenticated": ["192.168.1.99"], "bypass": [], "quarantine": []}
    write_desired_policy(conn, policy2)
    row = conn.execute(
        "SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1"
    ).fetchone()
    assert json.loads(row["desired_policy_json"]) == policy2

    count = conn.execute("SELECT COUNT(*) AS c FROM interception_runtime").fetchone()["c"]
    assert count == 1, "expected a single upserted singleton row, not a new row per write"


# --------------------------------------- scheduled full-lockout overlay

def _add_lockout_schedule(conn, name="Bedtime", is_global=1, days="mon", start="21:00", end="06:00"):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) VALUES (?, 'UTC', 1, ?, ?)",
        (name, is_global, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, ?, ?, ?)", (schedule_id, days, start, end),
    )
    conn.commit()


# Monday 2026-08-31 22:00 UTC -- inside the default "mon 21:00-06:00" window.
_DURING_LOCKOUT = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
# Monday 2026-08-31 12:00 UTC -- outside it.
_OUTSIDE_LOCKOUT = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)


def test_device_under_active_global_lockout_schedule_goes_to_quarantine(conn):
    _add_lockout_schedule(conn)
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn, now=_DURING_LOCKOUT)
    assert policy["quarantine"] == ["192.168.1.21"]
    assert policy["authenticated"] == []


def test_same_device_outside_the_lockout_window_is_unaffected(conn):
    _add_lockout_schedule(conn)
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")
    policy = compute_desired_policy(conn, now=_OUTSIDE_LOCKOUT)
    assert policy["authenticated"] == ["192.168.1.21"]
    assert policy["quarantine"] == []


def test_ignored_device_stays_bypass_even_during_an_active_lockout_schedule(conn):
    _add_lockout_schedule(conn)
    _add_device(conn, "aa:bb:cc:dd:ee:02", ignored=1)
    _bind(conn, "aa:bb:cc:dd:ee:02", "192.168.1.22")
    policy = compute_desired_policy(conn, now=_DURING_LOCKOUT)
    assert policy["bypass"] == ["192.168.1.22"]
    assert policy["quarantine"] == []


def test_manually_quarantined_device_is_unaffected_by_schedule_state_either_way(conn):
    # No lockout schedule at all -- a manual quarantine must still hold on
    # its own, independent of any schedule ever having been configured.
    _add_device(conn, "aa:bb:cc:dd:ee:03", quarantined_at=db.now_iso())
    _bind(conn, "aa:bb:cc:dd:ee:03", "192.168.1.23")
    policy = compute_desired_policy(conn, now=_OUTSIDE_LOCKOUT)
    assert policy["quarantine"] == ["192.168.1.23"]

    # And an active lockout schedule elsewhere changes nothing about it --
    # still just the one, already-explained reason it's quarantined.
    _add_lockout_schedule(conn)
    policy = compute_desired_policy(conn, now=_DURING_LOCKOUT)
    assert policy["quarantine"] == ["192.168.1.23"]


def test_bump_enabled_device_under_an_active_lockout_is_excluded_from_bump(conn):
    """The bump_v4 membership check must account for the QUARANTINE
    overlay this function applies for an active lockout_all schedule,
    not just the device's raw classify_device() result -- otherwise a
    bump-enabled, otherwise-authenticated device caught in a bedtime
    lockout would land in BOTH the quarantine set AND the bump set at
    once, violating bump_eligible()'s own documented invariant."""
    _add_lockout_schedule(conn)
    _add_device(conn, "aa:bb:cc:dd:ee:06", is_authenticated=1, bump_enabled=1)
    _bind(conn, "aa:bb:cc:dd:ee:06", "192.168.1.26")

    policy = compute_desired_policy(conn, now=_DURING_LOCKOUT)
    assert policy["quarantine"] == ["192.168.1.26"]
    assert policy["bump"] == [], "a quarantined-by-schedule device must never also be in the bump set"

    # Outside the lockout window, the exact same device is bump-eligible
    # again -- confirms this fix didn't just disable bump for it outright.
    policy = compute_desired_policy(conn, now=_OUTSIDE_LOCKOUT)
    assert policy["authenticated"] == ["192.168.1.26"]
    assert policy["bump"] == ["192.168.1.26"]


def test_non_lockout_schedule_never_triggers_the_quarantine_overlay(conn):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) "
        "VALUES ('School hours', 'UTC', 0, 1, ?)",
        (db.now_iso(),),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, ?, ?, ?)", (schedule_id, 'mon', '00:00', '23:59'),
    )
    conn.commit()
    _add_device(conn, "aa:bb:cc:dd:ee:04", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:04", "192.168.1.24")
    policy = compute_desired_policy(conn, now=_DURING_LOCKOUT)
    assert policy["authenticated"] == ["192.168.1.24"]
    assert policy["quarantine"] == []


def test_defaults_to_real_current_time_when_now_is_omitted(conn):
    # Just confirming the default path doesn't blow up and returns the
    # normal shape -- exact behavior for "right now" isn't asserted since
    # that would make the test's outcome depend on when it happens to run.
    _add_device(conn, "aa:bb:cc:dd:ee:05", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:05", "192.168.1.25")
    policy = compute_desired_policy(conn)
    assert "192.168.1.25" in policy["authenticated"] + policy["quarantine"]


def test_a_paused_users_new_device_is_quarantined_too(conn):
    """internal #42: pausing a kid used to stamp only the devices they had at
    that moment, so a new device (e.g. a fresh private MAC logged in at
    the portal) came back online. The pause lives on the user now."""
    user_id = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at, paused_at) "
        "VALUES ('kid1', 'kid1', 'x', ?, ?)",
        (db.now_iso(), db.now_iso()),
    ).lastrowid
    _add_device(conn, "aa:bb:cc:dd:ee:09", is_authenticated=1)
    conn.execute("UPDATE devices SET user_id = ? WHERE mac_address = 'aa:bb:cc:dd:ee:09'", (user_id,))
    conn.commit()
    _bind(conn, "aa:bb:cc:dd:ee:09", "192.168.1.29")

    policy = compute_desired_policy(conn)

    assert policy["quarantine"] == ["192.168.1.29"]
    assert policy["authenticated"] == []


def test_a_whole_house_pause_quarantines_a_device_that_joins_during_it(conn):
    """internal #42: the whole-house pause is household state, so a device that
    appears after the click is paused too -- except ignored (bypass) ones,
    same as before."""
    db.set_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, db.now_iso())
    _add_device(conn, "aa:bb:cc:dd:ee:10", is_authenticated=0)
    _bind(conn, "aa:bb:cc:dd:ee:10", "192.168.1.30")
    _add_device(conn, "aa:bb:cc:dd:ee:11", ignored=1)
    _bind(conn, "aa:bb:cc:dd:ee:11", "192.168.1.31")

    policy = compute_desired_policy(conn)

    assert policy["quarantine"] == ["192.168.1.30"]
    assert policy["bypass"] == ["192.168.1.31"]


def test_the_device_that_paused_the_house_stays_online(conn):
    """internal #76: the exempted (admin's) device is not quarantined by the
    whole-house pause overlay."""
    db.set_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, db.now_iso())
    admin = _add_device(conn, "aa:bb:cc:dd:ee:20", is_authenticated=1)
    _bind(conn, "aa:bb:cc:dd:ee:20", "192.168.1.40")
    db.set_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, str(admin["id"]))

    policy = compute_desired_policy(conn)

    assert policy["authenticated"] == ["192.168.1.40"]
    assert policy["quarantine"] == []


def test_excluded_ip_such_as_the_gateway_is_in_no_set(conn):
    """Discovery records the gateway like any neighbour; it must never
    land in a policy set, or the containment chain drops its forwarded
    packets while it's "unauthenticated"."""
    _add_device(conn, "aa:bb:cc:dd:ee:00", is_authenticated=0)
    _bind(conn, "aa:bb:cc:dd:ee:00", "192.168.1.1")
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=0)
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21")

    policy = compute_desired_policy(conn, exclude_ips=frozenset({"192.168.1.1"}))

    assert policy["unauthenticated"] == ["192.168.1.21"]
    assert all("192.168.1.1" not in ips for ips in policy.values())



# --------------------------------------- group-wide skip login

def _group(conn, name, **flags):
    conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, db.now_iso()))
    group_id = conn.execute("SELECT id FROM groups WHERE name = ?", (name,)).fetchone()["id"]
    for column, value in flags.items():
        conn.execute(f"UPDATE groups SET {column} = ? WHERE id = ?", (value, group_id))
    conn.commit()
    return group_id


def test_a_device_in_a_skip_login_group_is_authenticated_without_logging_in(conn):
    group_id = _group(conn, "Ads only", bypass_login=1)
    _add_device(conn, "aa:bb:cc:dd:ee:50", is_authenticated=0)
    conn.execute("UPDATE devices SET group_id = ? WHERE mac_address = 'aa:bb:cc:dd:ee:50'", (group_id,))
    conn.commit()
    _bind(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    policy = compute_desired_policy(conn)
    assert policy["authenticated"] == ["192.168.1.50"]
    assert policy["unauthenticated"] == []
    assert policy["bypass"] == []  # still filtered, unlike Ignore mode


def test_turning_a_groups_skip_login_off_sends_its_devices_back_to_login(conn):
    group_id = _group(conn, "Ads only", bypass_login=0)
    _add_device(conn, "aa:bb:cc:dd:ee:51", is_authenticated=0)
    conn.execute("UPDATE devices SET group_id = ? WHERE mac_address = 'aa:bb:cc:dd:ee:51'", (group_id,))
    conn.commit()
    _bind(conn, "aa:bb:cc:dd:ee:51", "192.168.1.51")
    assert compute_desired_policy(conn)["unauthenticated"] == ["192.168.1.51"]


def test_ignore_mode_still_wins_over_skip_login(conn):
    group_id = _group(conn, "Both", bypass_login=1, ignored=1)
    _add_device(conn, "aa:bb:cc:dd:ee:52", is_authenticated=0)
    conn.execute("UPDATE devices SET group_id = ? WHERE mac_address = 'aa:bb:cc:dd:ee:52'", (group_id,))
    conn.commit()
    _bind(conn, "aa:bb:cc:dd:ee:52", "192.168.1.52")
    assert compute_desired_policy(conn)["bypass"] == ["192.168.1.52"]


def test_write_desired_policy_does_not_write_an_unchanged_policy_again(conn):
    """internal #166: the reconcile loop calls this every 5 seconds."""
    policy = {"authenticated": ["192.168.1.21"], "unauthenticated": [], "bypass": [], "quarantine": []}
    write_desired_policy(conn, policy)
    before = conn.total_changes

    write_desired_policy(conn, policy)

    assert conn.total_changes == before


# ---- DNS-pinned connections' blocking (internal #134 phase 2) ----

def _user(conn, name="kid", enforce=0):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, dns_pin_enforce, created_at) "
        "VALUES (?, ?, 'x', ?, ?)", (name, name, enforce, db.now_iso())).lastrowid


def test_a_device_blocks_by_its_own_switch_or_its_persons(conn):
    kid = _user(conn, "kid", enforce=1)
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _add_device(conn, "aa:bb:cc:dd:ee:02", is_authenticated=1)
    _add_device(conn, "aa:bb:cc:dd:ee:03", is_authenticated=1)
    conn.execute("UPDATE devices SET user_id = ? WHERE mac_address = 'aa:bb:cc:dd:ee:01'", (kid,))
    conn.execute("UPDATE devices SET dns_pin_enforce = 1 WHERE mac_address = 'aa:bb:cc:dd:ee:02'")
    for n, mac in enumerate(("aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02", "aa:bb:cc:dd:ee:03"), start=1):
        _bind(conn, mac, f"192.168.1.{n}")

    policy = compute_desired_policy(conn)

    assert policy["pin_enforce"] == ["192.168.1.1", "192.168.1.2"]


def test_only_an_authenticated_device_blocks(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=0)
    conn.execute("UPDATE devices SET dns_pin_enforce = 1")
    _bind(conn, "aa:bb:cc:dd:ee:01", "192.168.1.5")
    assert compute_desired_policy(conn)["pin_enforce"] == []


def test_the_allow_list_is_the_policys_expected_set(conn):
    conn.execute("DELETE FROM dns_pin_expected")
    conn.execute("INSERT INTO dns_pin_expected (cidr, note, created_at) VALUES ('203.0.113.0/24', 'x', ?)",
                 (db.now_iso(),))
    assert compute_desired_policy(conn)["pin_expected"] == ["203.0.113.0/24"]


# ---- Tunnel peers in the pinning check (internal #214) ----

def _peer(conn, mac, address, key_byte):
    device_id = conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac,)).fetchone()["id"]
    conn.execute(
        "INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (?, ?, ?, ?)",
        (device_id, address, chr(key_byte) * 43 + "=", db.now_iso()),
    )


def test_authenticated_tunnel_peers_are_checked_and_may_block(conn):
    db.set_setting(conn, "tunnel_enabled", "1")
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _add_device(conn, "aa:bb:cc:dd:ee:02", is_authenticated=1)
    _add_device(conn, "aa:bb:cc:dd:ee:03", is_authenticated=0)
    conn.execute("UPDATE devices SET dns_pin_enforce = 1 WHERE mac_address != 'aa:bb:cc:dd:ee:02'")
    _peer(conn, "aa:bb:cc:dd:ee:01", "10.214.0.2", ord("A"))
    _peer(conn, "aa:bb:cc:dd:ee:02", "10.214.0.3", ord("B"))
    _peer(conn, "aa:bb:cc:dd:ee:03", "10.214.0.4", ord("C"))

    policy = compute_desired_policy(conn)

    assert policy["tunnel_pin"] == ["10.214.0.2", "10.214.0.3"]
    assert policy["pin_enforce"] == ["10.214.0.2"]
    assert policy["authenticated"] == []


def test_no_tunnel_addresses_while_the_feature_is_off(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _peer(conn, "aa:bb:cc:dd:ee:01", "10.214.0.2", ord("A"))
    assert compute_desired_policy(conn)["tunnel_pin"] == []


def test_a_paused_tunnel_peer_is_quarantined_away_from_home_too(conn):
    """internal #463: a paused or locked-out device's tunnel address was in no
    set, so the firewall and the DNS quarantine rule both missed it."""
    db.set_setting(conn, "tunnel_enabled", "1")
    _add_device(conn, "aa:bb:cc:dd:ee:01", is_authenticated=1)
    _add_device(conn, "aa:bb:cc:dd:ee:02", is_authenticated=1)
    _peer(conn, "aa:bb:cc:dd:ee:01", "10.214.0.2", ord("A"))
    _peer(conn, "aa:bb:cc:dd:ee:02", "10.214.0.3", ord("B"))
    user_id = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at, paused_at) VALUES ('kid', 'Kid', 'h', ?, ?)",
        (db.now_iso(), db.now_iso()),
    ).lastrowid
    conn.execute("UPDATE devices SET user_id = ? WHERE mac_address = 'aa:bb:cc:dd:ee:01'", (user_id,))

    policy = compute_desired_policy(conn)

    assert policy["quarantine"] == ["10.214.0.2"]
    assert policy["tunnel_pin"] == ["10.214.0.3"]
