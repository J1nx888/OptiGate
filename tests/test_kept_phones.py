"""common/kept_phones.py: a restore on the box a managed phone belongs to
leaves the phone's enrolment, tunnel and live settings alone (internal #819), and
says beforehand which phones it will cut off."""
from __future__ import annotations

import base64

import pytest

import backup
import db
import parent_secrets
import stored_secrets
import tunnel
from kept_phones import PhoneOutcome
from tunnel_key import BoxKey, KeyPair

AVA_MAC = "a8:bb:cc:dd:ee:01"
BEN_MAC = "a8:bb:cc:dd:ee:02"
RANGE = "10.66.0.0/24"
ENDPOINT = "198.51.100.20:51820"
PARENT_SECRET = base64.b64encode(bytes(range(parent_secrets.SECRET_BYTES))).decode("ascii")
OTHER_PARENT_SECRET = base64.b64encode(bytes(parent_secrets.SECRET_BYTES)).decode("ascii")


@pytest.fixture
def box(conn):
    """A box with protection away from home on."""
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    db.set_setting(conn, tunnel.RANGE_SETTING, RANGE)
    db.set_setting(conn, tunnel.ENDPOINT_SETTING, ENDPOINT)
    BoxKey(conn).ensure()

    return conn


def _user(conn, name: str) -> int:
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name.lower(), name, db.now_iso()),
    ).lastrowid


def _device(conn, mac: str, label: str, user_id: int | None = None) -> int:
    return conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, created_at) VALUES (?, ?, ?, ?)",
        (mac, label, user_id, db.now_iso()),
    ).lastrowid


def _enrol(conn, device_id: int, keys: str, address: str, secret: str = PARENT_SECRET) -> int:
    conn.execute(
        "INSERT INTO tunnel_peers (device_id, address, public_key, created_at, last_handshake_at, status, policy) "
        "VALUES (?, ?, ?, ?, ?, 'connected', 'allowed')",
        (device_id, address, f"tunnel-{keys}", db.now_iso(), db.now_iso()),
    )

    return conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, parent_secret) "
        "VALUES (?, ?, '1.0.0', ?, ?)",
        (device_id, f"signing-{keys}", db.now_iso(),
         stored_secrets.protect(parent_secrets.setting_name(device_id), secret)),
    ).lastrowid


def _backup(conn) -> tuple[dict, dict]:
    return backup.export_config(conn), backup.export_secrets(conn)


def _phone(conn, mac: str) -> dict | None:
    """The managed phone on the device with this MAC, with its tunnel and device."""
    row = conn.execute(
        """
        SELECT m.*, m.id AS managed_id, p.address, p.public_key, p.status, p.policy, d.label, d.user_id, d.ignored,
               d.needs_owner, d.is_authenticated
        FROM devices d JOIN managed_devices m ON m.device_id = d.id JOIN tunnel_peers p ON p.device_id = d.id
        WHERE d.mac_address = ?
        """, (mac,),
    ).fetchone()

    return dict(row) if row is not None else None


def _parent_secret(conn, mac: str) -> str:
    phone = _phone(conn, mac)

    return stored_secrets.reveal(parent_secrets.setting_name(phone["device_id"]), phone["parent_secret"])


def _no_stand_ins(conn) -> bool:
    return conn.execute("SELECT 1 FROM devices WHERE id < 0").fetchone() is None


@pytest.mark.parametrize("full", [True, False], ids=["full", "configuration-only"])
def test_a_phone_set_up_since_the_backup_keeps_its_enrolment_and_tunnel(box, full):
    ava = _user(box, "Ava")
    device = _device(box, AVA_MAC, "Ava's phone", ava)
    data, secrets = _backup(box)
    _enrol(box, device, "ava", "10.66.0.2")
    before = _phone(box, AVA_MAC)

    assert backup.phone_outcomes(box, data, secrets if full else None) == [PhoneOutcome("Ava's phone", True)]
    backup.restore_config(box, data, secrets if full else None)

    assert _phone(box, AVA_MAC) == before
    assert _parent_secret(box, AVA_MAC) == PARENT_SECRET
    assert _no_stand_ins(box)


def test_a_phone_whose_device_the_backup_doesnt_know_keeps_that_too(box):
    ava = _user(box, "Ava")
    data, secrets = _backup(box)
    _enrol(box, _device(box, AVA_MAC, "Ava's phone", ava), "ava", "10.66.0.2")
    box.execute("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source) "
                "SELECT id, mac_address, '192.168.1.21', ?, ?, 'snapshot' FROM devices", (db.now_iso(), db.now_iso()))
    before = _phone(box, AVA_MAC)

    backup.restore_config(box, data, secrets)

    assert _phone(box, AVA_MAC) == before
    assert box.execute("SELECT device_id FROM device_bindings").fetchone()["device_id"] == before["device_id"]


def test_a_kept_phone_whose_child_the_backup_doesnt_know_waits_for_an_owner(box):
    data, secrets = _backup(box)
    _enrol(box, _device(box, AVA_MAC, "Ava's phone", _user(box, "Ava")), "ava", "10.66.0.2")

    backup.restore_config(box, data, secrets)

    phone = _phone(box, AVA_MAC)
    assert (phone["user_id"], phone["needs_owner"]) == (None, 1)


def test_a_phone_set_up_since_isnt_put_back_outside_the_filter(box):
    """The backup is from when nobody had said whose the device is; Ignore
    or a waiting sign-in would leave a managed phone with no internet."""
    ava = _user(box, "Ava")
    device = _device(box, AVA_MAC, "Somebody's phone")
    box.execute("UPDATE devices SET ignored = 1, is_authenticated = 0")
    data, secrets = _backup(box)
    box.execute("UPDATE devices SET ignored = 0, is_authenticated = 1, user_id = ?", (ava,))
    _enrol(box, device, "ava", "10.66.0.2")

    backup.restore_config(box, data, secrets)

    phone = _phone(box, AVA_MAC)
    assert (phone["ignored"], phone["is_authenticated"], phone["user_id"]) == (0, 1, ava)


def test_live_settings_stay_as_they_are(box):
    device = _device(box, AVA_MAC, "Ava's phone", _user(box, "Ava"))
    managed_id = _enrol(box, device, "ava", "10.66.0.2")
    data, secrets = _backup(box)
    box.execute("UPDATE managed_devices SET hold = 'lock', hold_at = ?, safety_scan = 1, location_sharing = 1, "
                "last_request_ms = 77", (db.now_iso(),))
    box.execute("INSERT INTO managed_safety_categories (managed_device_id, category, handling) VALUES (?, 'x', 'list')",
                (managed_id,))
    box.execute("INSERT INTO managed_safety_alerts (managed_device_id, kind, record, found_at, received_at) "
                "VALUES (?, 'other_flag', '{}', ?, ?)", (managed_id, db.now_iso(), db.now_iso()))
    before = _phone(box, AVA_MAC)

    backup.restore_config(box, data, secrets)

    assert _phone(box, AVA_MAC) == before
    assert box.execute("SELECT handling FROM managed_safety_categories").fetchone()["handling"] == "list"
    assert box.execute("SELECT COUNT(*) FROM managed_safety_alerts").fetchone()[0] == 1


def test_a_phone_set_up_again_since_the_backup_keeps_its_newer_keys(box):
    device = _device(box, AVA_MAC, "Ava's phone")
    _enrol(box, device, "old", "10.66.0.2")
    data, secrets = _backup(box)
    box.execute("DELETE FROM managed_devices")
    box.execute("DELETE FROM tunnel_peers")
    _enrol(box, device, "new", "10.66.0.3", OTHER_PARENT_SECRET)

    backup.restore_config(box, data, secrets)

    phone = _phone(box, AVA_MAC)
    assert (phone["signing_key"], phone["address"]) == ("signing-new", "10.66.0.3")
    assert _parent_secret(box, AVA_MAC) == OTHER_PARENT_SECRET


def test_a_kept_phone_wins_the_tunnel_address_of_one_that_is_gone(box):
    ben = _device(box, BEN_MAC, "Ben's phone")
    _enrol(box, ben, "ben", "10.66.0.2")
    data, secrets = _backup(box)
    box.execute("DELETE FROM devices")
    _enrol(box, _device(box, AVA_MAC, "Ava's phone"), "ava", "10.66.0.2")

    backup.restore_config(box, data, secrets)

    assert _phone(box, AVA_MAC)["address"] == "10.66.0.2"
    assert _phone(box, BEN_MAC) is None
    assert box.execute("SELECT 1 FROM devices WHERE mac_address = ?", (BEN_MAC,)).fetchone() is not None


def test_the_kept_phones_tunnel_settings_stay(box):
    db.set_setting(box, tunnel.ENABLED_SETTING, "0")
    db.set_setting(box, tunnel.RANGE_SETTING, "10.77.0.0/24")
    db.set_setting(box, tunnel.ENDPOINT_SETTING, "198.51.100.99:51820")
    data, secrets = _backup(box)
    db.set_setting(box, tunnel.ENABLED_SETTING, "1")
    db.set_setting(box, tunnel.RANGE_SETTING, RANGE)
    db.set_setting(box, tunnel.ENDPOINT_SETTING, ENDPOINT)
    _enrol(box, _device(box, AVA_MAC, "Ava's phone"), "ava", "10.66.0.2")

    backup.restore_config(box, data, secrets)

    assert tunnel.enabled(box)
    assert db.get_setting(box, tunnel.RANGE_SETTING) == RANGE
    assert db.get_setting(box, tunnel.ENDPOINT_SETTING) == ENDPOINT


def test_another_boxs_backup_replaces_this_ones_phones_and_the_preview_says_so(box):
    _enrol(box, _device(box, AVA_MAC, "Ava's phone"), "ava", "10.66.0.2")
    data, secrets = _backup(box)
    box.execute("DELETE FROM devices")
    stored_secrets.set_secret(box, BoxKey.NAME, KeyPair().private_key)
    _enrol(box, _device(box, BEN_MAC, "Ben's phone"), "ben", "10.66.0.2")

    assert backup.phone_outcomes(box, data, secrets) == [PhoneOutcome("Ben's phone", False)]
    backup.restore_config(box, data, secrets)

    assert _phone(box, BEN_MAC) is None
    restored = _phone(box, AVA_MAC)
    assert (restored["signing_key"], restored["status"]) == ("signing-ava", "pending")
    assert _parent_secret(box, AVA_MAC) == PARENT_SECRET


def test_a_backup_that_brings_back_a_lost_tunnel_key_keeps_the_phones_that_use_it(box):
    device = _device(box, AVA_MAC, "Ava's phone")
    _enrol(box, device, "ava", "10.66.0.2")
    data, secrets = _backup(box)
    stored_secrets.set_secret(box, BoxKey.NAME, KeyPair().private_key)
    box.execute("UPDATE managed_devices SET hold = 'pause', hold_at = ?, parent_secret = NULL", (db.now_iso(),))

    assert backup.phone_outcomes(box, data, secrets) == [PhoneOutcome("Ava's phone", True)]
    backup.restore_config(box, data, secrets)

    assert _phone(box, AVA_MAC)["hold"] == "pause"
    assert BoxKey(box).private_key() == secrets[BoxKey.NAME]
    assert _parent_secret(box, AVA_MAC) == PARENT_SECRET


def test_a_new_device_id_seals_the_parent_secret_again(box):
    other = _device(box, BEN_MAC, "Ben's laptop")
    data, _secrets = _backup(box)
    box.execute("UPDATE sqlite_sequence SET seq = 0 WHERE name = 'devices'")
    box.execute("DELETE FROM devices")
    assert _device(box, AVA_MAC, "Ava's phone") == other
    _enrol(box, other, "ava", "10.66.0.2")

    backup.restore_config(box, data)

    assert _phone(box, AVA_MAC)["device_id"] != other
    assert _parent_secret(box, AVA_MAC) == PARENT_SECRET


def test_a_restore_that_fails_leaves_the_phones_as_they_were(box):
    _enrol(box, _device(box, AVA_MAC, "Ava's phone"), "ava", "10.66.0.2")
    data, secrets = _backup(box)
    data["devices"].append(dict(data["devices"][0]))
    before = _phone(box, AVA_MAC)

    with pytest.raises(backup.RestoreError):
        backup.restore_config(box, data, secrets)

    assert _phone(box, AVA_MAC) == before
    assert _no_stand_ins(box)


def test_the_preview_writes_nothing(box):
    _enrol(box, _device(box, AVA_MAC, "Ava's phone"), "ava", "10.66.0.2")
    data, secrets = _backup(box)
    changes = box.total_changes

    backup.phone_outcomes(box, data, secrets)

    assert box.total_changes == changes
