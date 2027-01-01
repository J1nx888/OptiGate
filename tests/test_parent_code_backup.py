"""A managed phone's parent-code secret in a backup (internal #484,
common/parent_secrets.py): only inside the encrypted envelope, and sealed
again under this install's key on restore."""
from __future__ import annotations

import base64
import json

import pytest

import backup
import db
import parent_secrets
import stored_secrets

SECRET = base64.b64encode(bytes(range(20))).decode("ascii")


def _managed_phone(conn, mac="aa:bb:cc:dd:ee:10", secret: str | None = SECRET) -> int:
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, created_at) VALUES (?, 'Spare phone', ?)", (mac, db.now_iso()),
    ).lastrowid
    name = parent_secrets.setting_name(device_id)
    conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, parent_secret) "
        "VALUES (?, ?, '0.1.35', ?, ?)",
        (device_id, f"key-{mac}", db.now_iso(), stored_secrets.protect(name, secret) if secret else None),
    )
    return device_id


def _stored(conn, device_id):
    return conn.execute("SELECT parent_secret FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()[0]


def test_the_secret_is_only_in_the_envelope(conn):
    device = _managed_phone(conn)

    config = json.dumps(backup.export_config(conn))
    secrets = backup.export_secrets(conn)

    assert SECRET not in config
    assert "parent_secret" not in config
    assert secrets[parent_secrets.setting_name(device)] == SECRET


def test_a_full_restore_seals_it_again(conn):
    device = _managed_phone(conn)
    data, secrets = backup.export_config(conn), backup.export_secrets(conn)
    conn.execute("UPDATE managed_devices SET parent_secret = NULL")

    backup.restore_config(conn, data, secrets)

    stored = _stored(conn, device)
    assert stored.startswith(stored_secrets.PREFIX)
    assert stored_secrets.reveal(parent_secrets.setting_name(device), stored) == SECRET


def test_a_configuration_only_restore_on_new_hardware_has_no_secret(conn):
    device = _managed_phone(conn)
    data = backup.export_config(conn)
    conn.execute("DELETE FROM devices")

    backup.restore_config(conn, data)

    assert _stored(conn, device) is None


def test_a_phone_without_a_secret_or_with_an_unreadable_one_is_left_out(conn):
    _managed_phone(conn, "aa:bb:cc:dd:ee:11", secret=None)
    unreadable = _managed_phone(conn, "aa:bb:cc:dd:ee:12")
    conn.execute("UPDATE managed_devices SET parent_secret = 'enc:v1:AAAA' WHERE device_id = ?", (unreadable,))

    assert not [name for name in backup.export_secrets(conn) if name.startswith(parent_secrets.PREFIX)]


def test_a_damaged_secret_refuses_the_restore(conn):
    device = _managed_phone(conn)
    data = backup.export_config(conn)

    with pytest.raises(backup.RestoreError, match="damaged"):
        backup.restore_config(conn, data, {parent_secrets.setting_name(device): "not-a-secret"})


def test_a_secret_for_a_phone_the_backup_lacks_is_skipped(conn):
    _managed_phone(conn)
    data = backup.export_config(conn)

    backup.restore_config(conn, data, {parent_secrets.setting_name(999999): SECRET})

    assert conn.execute("SELECT COUNT(*) FROM managed_devices WHERE device_id = 999999").fetchone()[0] == 0


@pytest.mark.parametrize("name,device", [
    ("managed_parent_secret:12", 12), ("managed_parent_secret:x", None), ("managed_parent_secret:\u00b2", None),
    ("yt_api_key", None),
], ids=["phone", "not-a-number", "a-digit-int-refuses", "other-setting"])
def test_names(name, device):
    assert parent_secrets.device_of(name) == device
