"""controller/desired_state.py: building a real DesiredState from the
devices/device_bindings tables."""
from __future__ import annotations

import db
import desired_state
import identity
from desired_state import db_backed_desired_state
from ipc_client import Target

GATEWAY = Target(ip="192.168.1.1", mac="aa:bb:cc:dd:ee:00")


def _add_device(conn, mac_address, ignored=0):
    conn.execute(
        "INSERT INTO devices (mac_address, ignored, created_at) VALUES (?, ?, ?)",
        (mac_address, ignored, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM devices WHERE mac_address = ?", (mac_address,)).fetchone()


def test_no_devices_yields_empty_target_list(conn):
    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.gateway == GATEWAY
    assert desired.targets == ()


def test_device_with_active_binding_becomes_a_target(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")

    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == (Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01"),)


def test_device_with_no_binding_is_excluded(conn):
    """A known device that hasn't been observed on the network yet (no
    device_bindings row) contributes no target -- there's no IP to
    poison anyone with."""
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == ()


def test_ignored_device_is_excluded_even_with_an_active_binding(conn):
    """ignored stands in for the design's bypass_v4 class -- see
    db_backed_desired_state's own doc comment."""
    _add_device(conn, "aa:bb:cc:dd:ee:01", ignored=1)
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")

    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == ()


def test_device_in_an_ignored_group_is_excluded_even_with_an_active_binding(conn):
    """Group-level ignore excludes a device the same way its own
    `ignored` bit does, even though the device's own column reads 0."""
    conn.execute("INSERT INTO groups (name, ignored, created_at) VALUES ('IoT', 1, ?)", (db.now_iso(),))
    conn.commit()
    group_id = conn.execute("SELECT id FROM groups WHERE name = 'IoT'").fetchone()["id"]
    conn.execute(
        "INSERT INTO devices (mac_address, group_id, ignored, created_at) VALUES (?, ?, 0, ?)",
        ("aa:bb:cc:dd:ee:01", group_id, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")

    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == ()


def test_deactivated_binding_is_excluded(conn):
    """A device whose binding got superseded (see
    identity.record_binding's conflict handling) must not still show up
    as a target using its old, no-longer-valid IP."""
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(
        conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink", seen_at="2026-08-29T00:00:00Z"
    )
    identity.record_binding(
        conn, "aa:bb:cc:dd:ee:01", "192.168.1.22", source="rtnetlink", seen_at="2026-08-29T01:00:00Z"
    )

    desired = db_backed_desired_state(conn, GATEWAY)
    assert [(t.ip, t.mac) for t in desired.targets] == [("192.168.1.22", "aa:bb:cc:dd:ee:01")]  # (presence is covered below)


def test_multiple_devices_all_included(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    _add_device(conn, "aa:bb:cc:dd:ee:02")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.22", source="rtnetlink")

    desired = db_backed_desired_state(conn, GATEWAY)
    assert set(desired.targets) == {
        Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01"),
        Target(ip="192.168.1.22", mac="aa:bb:cc:dd:ee:02"),
    }


def test_device_with_two_simultaneously_active_bindings_contributes_only_the_freshest(conn):
    """Mirrors test_identity_bindings.py's equivalent case -- a
    theoretical overlap where more than one binding for a device is
    marked active at once must not produce two targets for one MAC."""
    device = _add_device(conn, "aa:bb:cc:dd:ee:01")
    conn.execute(
        "INSERT INTO device_bindings "
        "(device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, 'aa:bb:cc:dd:ee:01', '192.168.1.21', ?, ?, 'snapshot', 1)",
        (device["id"], "2026-08-29T00:00:00Z", "2026-08-29T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO device_bindings "
        "(device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, 'aa:bb:cc:dd:ee:01', '192.168.1.22', ?, ?, 'snapshot', 1)",
        (device["id"], "2026-08-29T01:00:00Z", "2026-08-29T01:00:00Z"),
    )

    desired = db_backed_desired_state(conn, GATEWAY)
    assert [(t.ip, t.mac) for t in desired.targets] == [("192.168.1.22", "aa:bb:cc:dd:ee:01")]  # (presence is covered below)


def test_brand_new_mac_with_no_pre_existing_devices_row_still_becomes_a_target(conn):
    """A MAC observed with no devices row ever created for it must still
    become a target, not silently fall out of scope with device_id = NULL
    and get full, unfiltered access. record_binding() auto-creates a
    fresh, unassociated (PREAUTH) devices row the first time a MAC is
    seen, which is what makes it show up here at all."""
    identity.record_binding(conn, "aa:bb:cc:dd:ee:99", "192.168.1.99", source="rtnetlink")

    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == (Target(ip="192.168.1.99", mac="aa:bb:cc:dd:ee:99"),)


def test_full_duplex_flag_passed_through(conn):
    desired = db_backed_desired_state(conn, GATEWAY, full_duplex=True)
    assert desired.full_duplex is True


def test_deleting_a_device_does_not_drop_its_active_binding_out_of_scope(conn):
    """Deleting a device row must not silently remove it from
    ARP-spoofing scope (device_bindings.device_id -> NULL via ON DELETE
    SET NULL) -- that would be an unconditional bypass for anyone who
    deletes their own device. The orphaned binding must still become a
    target, falling back to the same safe PREAUTH treatment a
    genuinely-new device gets."""
    device = _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")
    conn.execute("DELETE FROM devices WHERE id = ?", (device["id"],))
    conn.commit()
    assert conn.execute("SELECT device_id FROM device_bindings").fetchone()["device_id"] is None

    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == (Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01"),)


def test_two_orphaned_bindings_from_different_deleted_devices_both_stay_in_scope(conn):
    """Regression guard for a real, adjacent bug this fix could have
    introduced: keying the dedup-by-device set on device_id instead of
    mac_address would make every orphaned binding collide on the same
    NULL, silently dropping all but the first deleted device."""
    device1 = _add_device(conn, "aa:bb:cc:dd:ee:01")
    device2 = _add_device(conn, "aa:bb:cc:dd:ee:02")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.22", source="rtnetlink")
    conn.execute("DELETE FROM devices WHERE id IN (?, ?)", (device1["id"], device2["id"]))
    conn.commit()

    desired = db_backed_desired_state(conn, GATEWAY)
    assert set(desired.targets) == {
        Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01"),
        Target(ip="192.168.1.22", mac="aa:bb:cc:dd:ee:02"),
    }


def test_orphaned_binding_from_a_previously_ignored_device_is_still_excluded_if_recreated_ignored(conn):
    """Guards the JOIN-direction fix's own COALESCE: an orphaned binding
    has no devices row at all, so it must default to IN-scope (PREAUTH),
    never accidentally excluded by a bare `d.ignored = 0` that would
    silently pass for NULL in a naive rewrite. This pins the opposite,
    still-correct case: a REAL devices row that says ignored=1 keeps
    excluding it, same as before this fix."""
    _add_device(conn, "aa:bb:cc:dd:ee:01", ignored=1)
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")

    desired = db_backed_desired_state(conn, GATEWAY)
    assert desired.targets == ()


# ---- presence: an unconfirmed device is "absent" (GH: DHCP address walk, 2026-10-09) ----

def test_a_freshly_confirmed_device_is_present(conn):
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="snapshot", confirmed=True)

    (target,) = db_backed_desired_state(conn, GATEWAY).targets

    assert target.absent is False


def test_a_device_not_confirmed_for_a_while_is_absent_but_still_a_target(conn):
    """It must stay a target so it is intercepted the moment it comes back."""
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="snapshot", confirmed=True,
                            seen_at=db.iso_secs_ago(desired_state.PRESENT_WITHIN_SECONDS + 60))

    (target,) = db_backed_desired_state(conn, GATEWAY).targets

    assert (target.ip, target.absent) == ("192.168.1.21", True)


def test_a_device_never_confirmed_is_absent(conn):
    """Only seen as an unverified (STALE) neighbour entry so far."""
    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="snapshot", confirmed=False)

    (target,) = db_backed_desired_state(conn, GATEWAY).targets

    assert target.absent is True


def test_presence_changing_makes_a_new_generation_but_order_does_not():
    from reconcile import DesiredState
    a = Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01")
    b = Target(ip="192.168.1.22", mac="aa:bb:cc:dd:ee:02")
    base = DesiredState(gateway=GATEWAY, targets=(a, b))
    assert base.target_key() == DesiredState(gateway=GATEWAY, targets=(b, a)).target_key()
    gone = DesiredState(gateway=GATEWAY, targets=(Target(ip=a.ip, mac=a.mac, absent=True), b))
    assert base.target_key() != gone.target_key()


def test_absent_is_on_the_wire_only_when_true():
    assert Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01").to_wire() == {"ip": "192.168.1.21", "mac": "aa:bb:cc:dd:ee:01"}
    assert Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01", absent=True).to_wire()["absent"] is True


# ---- interception turned off from the dashboard (internal #142) ----

def test_no_device_is_a_target_while_interception_is_turned_off(conn):
    """No targets at all: the worker's corrective pass then sends every
    device it was intercepting back to the gateway."""
    import interception_off

    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")
    interception_off.turn_off(conn, "until_on", by="alex", client_ip="192.168.1.50")

    desired = db_backed_desired_state(conn, GATEWAY, full_duplex=True)
    assert desired.targets == ()
    assert desired.gateway == GATEWAY and desired.full_duplex is True


def test_devices_are_targets_again_once_a_timed_off_has_ended(conn):
    from datetime import datetime, timedelta, timezone

    import interception_off

    _add_device(conn, "aa:bb:cc:dd:ee:01")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")
    interception_off.turn_off(conn, "15m", by="alex", client_ip="192.168.1.50",
                              now=datetime.now(timezone.utc) - timedelta(minutes=16))

    assert [t.ip for t in db_backed_desired_state(conn, GATEWAY).targets] == ["192.168.1.21"]


def test_an_off_setting_that_can_not_be_read_raises_so_nothing_new_is_applied(conn):
    import pytest

    import interception_off

    db.set_setting(conn, interception_off.SETTING, "not json")
    with pytest.raises(ValueError):
        db_backed_desired_state(conn, GATEWAY)
