"""Protection away from home, slice 2 (internal #214, the internal design notes):
the box's key pair (common/tunnel_key.py) and the file the controller
writes it to for tunnel-manager (controller/tunnel_key_file.py)."""
from __future__ import annotations

import base64
import os
import stat
import sys

import pytest

import backup
import db
import stored_secrets
import tunnel
from tunnel_key import BoxKey, BoxKeyUnreadable
from tunnel_key_file import EVENT_SOURCE, BoxKeyFile


def _on(conn):
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")


# ---- the key ----

def test_the_box_key_is_made_once_and_kept(conn):
    key = BoxKey(conn)
    assert key.private_key() is None

    made = key.ensure()

    assert len(base64.b64decode(made)) == 32
    assert key.ensure() == made


def test_the_box_key_is_stored_encrypted(conn):
    made = BoxKey(conn).ensure()

    stored = db.get_setting(conn, BoxKey.NAME)
    assert stored.startswith(stored_secrets.PREFIX)
    assert made not in stored


def test_the_public_key_matches_the_private_key(conn):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = BoxKey(conn)
    assert key.public_key() is None

    private = X25519PrivateKey.from_private_bytes(base64.b64decode(key.ensure()))
    expected = base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()

    assert key.public_key() == expected


def test_the_box_key_is_a_secret_a_backup_carries_only_encrypted(conn):
    assert BoxKey.NAME in stored_secrets.SECRET_SETTINGS
    assert BoxKey.NAME in backup.ENCRYPTED_SETTINGS

    BoxKey(conn).ensure()

    assert BoxKey.NAME not in backup.export_config(conn)["settings"]


def _lose_the_secrets_volume(monkeypatch, tmp_path):
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "another-volume.key"))
    stored_secrets.ensure_key()


def test_a_key_that_cant_be_opened_is_never_replaced_on_its_own(conn, tmp_path, monkeypatch):
    BoxKey(conn).ensure()
    stored = db.get_setting(conn, BoxKey.NAME)
    _lose_the_secrets_volume(monkeypatch, tmp_path)

    with pytest.raises(BoxKeyUnreadable):
        BoxKey(conn).ensure()

    assert BoxKey(conn).unreadable()
    assert db.get_setting(conn, BoxKey.NAME) == stored


def test_a_key_set_to_nothing_is_made_again(conn):
    db.set_setting(conn, BoxKey.NAME, "")

    assert BoxKey(conn).ensure()
    assert not BoxKey(conn).unreadable()


# ---- the file ----

def test_no_key_and_no_file_while_the_feature_is_off(conn, tmp_path):
    path = tmp_path / "box.key"

    BoxKeyFile(str(path)).sync(conn)

    assert not path.exists()
    assert BoxKey(conn).private_key() is None


def test_switching_the_feature_on_writes_the_stored_key(conn, tmp_path):
    path = tmp_path / "box.key"
    _on(conn)

    BoxKeyFile(str(path)).sync(conn)

    assert path.read_text(encoding="ascii") == BoxKey(conn).private_key()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no Unix file modes")
def test_the_key_file_is_readable_by_its_owner_only(conn, tmp_path):
    path = tmp_path / "box.key"
    _on(conn)

    BoxKeyFile(str(path)).sync(conn)

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_a_restored_key_replaces_the_file(conn, tmp_path):
    path = tmp_path / "box.key"
    _on(conn)
    key_file = BoxKeyFile(str(path))
    key_file.sync(conn)

    restored = base64.b64encode(bytes(range(32))).decode()
    stored_secrets.set_secret(conn, BoxKey.NAME, restored)
    key_file.sync(conn)

    assert path.read_text(encoding="ascii") == restored


def test_switching_the_feature_off_removes_the_file_but_keeps_the_key(conn, tmp_path):
    path = tmp_path / "box.key"
    _on(conn)
    key_file = BoxKeyFile(str(path))
    key_file.sync(conn)
    made = BoxKey(conn).private_key()

    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    key_file.sync(conn)

    assert not path.exists()
    assert BoxKey(conn).private_key() == made


def test_a_key_that_cant_be_opened_is_taken_back_from_the_file(conn, tmp_path, monkeypatch):
    path = tmp_path / "box.key"
    _on(conn)
    key_file = BoxKeyFile(str(path))
    key_file.sync(conn)
    made = path.read_text(encoding="ascii")
    _lose_the_secrets_volume(monkeypatch, tmp_path)

    key_file.sync(conn)

    assert BoxKey(conn).private_key() == made == path.read_text(encoding="ascii")
    events = conn.execute("SELECT severity FROM system_events WHERE source = ?", (EVENT_SOURCE,)).fetchall()
    assert [row["severity"] for row in events] == ["recovery"]


@pytest.mark.parametrize("copy", [None, "", "damaged", "AAAA"], ids=["none", "empty", "not-base64", "too-short"])
def test_without_a_copy_the_failure_is_said_and_no_key_is_made(conn, tmp_path, monkeypatch, copy):
    path = tmp_path / "box.key"
    _on(conn)
    BoxKey(conn).ensure()
    stored = db.get_setting(conn, BoxKey.NAME)
    _lose_the_secrets_volume(monkeypatch, tmp_path)
    if copy is not None:
        path.write_text(copy)

    with pytest.raises(BoxKeyUnreadable):
        BoxKeyFile(str(path)).sync(conn)

    assert db.get_setting(conn, BoxKey.NAME) == stored


def test_the_key_file_needs_a_path():
    with pytest.raises(ValueError):
        BoxKeyFile("")
