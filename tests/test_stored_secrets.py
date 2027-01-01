"""common/stored_secrets.py (internal #176): the YouTube API key and the box's
other keys are encrypted in the database, under a key kept in a file
outside it; and nothing reads or writes those settings any other way."""
from __future__ import annotations

import base64
import os
import re
import sqlite3
import threading
from pathlib import Path

import pytest

import backup
import db
import integration_folders
import stored_secrets
import system_events

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "secrets_test.db")
    connection = db.get_conn()
    db.init_db(connection)
    yield connection
    connection.close()


def _raw(conn, name):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (name,)).fetchone()
    return row["value"] if row else None


def _events(conn):
    return [r["message"] for r in conn.execute("SELECT message FROM system_events WHERE source = 'stored_secrets'")]


def test_a_secret_is_never_stored_readable(conn):
    stored_secrets.set_secret(conn, "yt_api_key", "AIzaTheRealKey")
    raw = _raw(conn, "yt_api_key")
    assert raw.startswith("enc:v1:") and "AIzaTheRealKey" not in raw
    assert b"AIzaTheRealKey" not in base64.b64decode(raw[len("enc:v1:"):])
    assert stored_secrets.get_secret(conn, "yt_api_key") == "AIzaTheRealKey"
    status = stored_secrets.status(conn)
    assert {key: status.pop(key) for key in ("ntfy_token", "yt_api_key")} == {
        "ntfy_token": "not set", "yt_api_key": "encrypted"}
    # Each integration folder's own (internal #152): none set.
    assert set(status.values()) <= {"not set"}


def test_the_database_file_alone_does_not_contain_it(conn, tmp_path):
    stored_secrets.set_secret(conn, "ntfy_token", "rollback-secret-pw-12345")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for path in tmp_path.glob("secrets_test.db*"):
        assert b"rollback-secret-pw-12345" not in path.read_bytes()
    # ...and the key is somewhere else, readable by its owner only where the
    # system has such modes.
    key_file = Path(stored_secrets.key_path())
    assert key_file.exists() and key_file.parent != tmp_path
    assert len(base64.b64decode(key_file.read_bytes().strip())) == 32
    if os.name != "nt":
        assert key_file.stat().st_mode & 0o777 == 0o400


def test_not_set_and_empty_stay_empty(conn):
    assert stored_secrets.get_secret(conn, "yt_api_key") == ""
    assert stored_secrets.get_secret(conn, "yt_api_key", "fallback") == "fallback"
    stored_secrets.set_secret(conn, "yt_api_key", "")
    assert _raw(conn, "yt_api_key") == ""
    assert stored_secrets.protect("yt_api_key", "") == ""


def test_an_unchanged_value_is_not_rewritten(conn):
    stored_secrets.set_secret(conn, "yt_api_key", "AIzaSame")
    first = _raw(conn, "yt_api_key")
    stored_secrets.set_secret(conn, "yt_api_key", "AIzaSame")
    assert _raw(conn, "yt_api_key") == first
    stored_secrets.set_secret(conn, "yt_api_key", "AIzaOther")
    assert _raw(conn, "yt_api_key") != first
    assert stored_secrets.get_secret(conn, "yt_api_key") == "AIzaOther"


def test_one_settings_value_cannot_be_moved_into_another_row(conn):
    stored_secrets.set_secret(conn, "yt_api_key", "AIzaKey")
    db.set_setting(conn, "ntfy_token", _raw(conn, "yt_api_key"))
    assert stored_secrets.get_secret(conn, "ntfy_token") == ""
    assert "can't be opened" in _events(conn)[0]


def test_a_value_from_before_encryption_is_read_and_then_converted(conn):
    db.set_setting(conn, "ntfy_token", "old-plain-pw")
    db.set_setting(conn, "yt_api_key", "AIzaOldPlain")
    assert stored_secrets.get_secret(conn, "ntfy_token") == "old-plain-pw"
    assert stored_secrets.status(conn)["ntfy_token"] == "plain text"
    assert stored_secrets.encrypt_stored(conn) == ["yt_api_key", "ntfy_token"]
    assert _raw(conn, "ntfy_token").startswith("enc:v1:")
    assert stored_secrets.get_secret(conn, "ntfy_token") == "old-plain-pw"
    assert stored_secrets.encrypt_stored(conn) == []


def test_decrypt_puts_them_back_for_a_rollback(conn):
    stored_secrets.set_secret(conn, "ntfy_token", "pw")
    assert stored_secrets.decrypt_stored(conn) == ["ntfy_token"]
    assert _raw(conn, "ntfy_token") == "pw"


def test_a_lost_or_replaced_key_fails_closed_and_says_so(conn, monkeypatch, tmp_path):
    stored_secrets.set_secret(conn, "ntfy_token", "pw")
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "another.key"))
    stored_secrets._key_cache.clear()
    assert stored_secrets.get_secret(conn, "ntfy_token") == ""  # never garbage, never the ciphertext
    assert stored_secrets.status(conn)["ntfy_token"] == "unreadable"
    assert "Stored secret unavailable" in _events(conn)[0]
    assert "pw" not in _events(conn)[0].split("ntfy_token")[0]
    with pytest.raises(stored_secrets.StoredSecretError):
        stored_secrets.decrypt_stored(conn)
    # Reading never creates a key: that would hide the loss.
    assert not (tmp_path / "another.key").exists()
    # Saving the secret again recovers.
    stored_secrets.set_secret(conn, "ntfy_token", "new-pw")
    assert stored_secrets.get_secret(conn, "ntfy_token") == "new-pw"


def test_a_secret_problem_that_cannot_go_into_events_says_why(conn, monkeypatch, caplog):
    def locked(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(system_events, "log_event", locked)
    conn.execute("INSERT INTO settings (key, value) VALUES ('ntfy_token', 'enc:v1:AAAA')")

    assert stored_secrets.get_secret(conn, "ntfy_token") == ""
    assert "Stored secret unavailable" in caplog.text and "database is locked" in caplog.text


def test_a_damaged_value_or_key_file_fails_closed(conn):
    db.set_setting(conn, "yt_api_key", "enc:v1:!!!not base64")
    assert stored_secrets.get_secret(conn, "yt_api_key") == ""
    stored_secrets.set_secret(conn, "ntfy_token", "pw")
    Path(stored_secrets.key_path()).chmod(0o600)
    Path(stored_secrets.key_path()).write_bytes(b"too short")
    stored_secrets._key_cache.clear()
    assert stored_secrets.get_secret(conn, "ntfy_token") == ""


def test_a_secret_is_not_stored_at_all_when_it_cannot_be_encrypted(conn, monkeypatch, tmp_path):
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "no-such-directory" / "k.key"))
    stored_secrets._key_cache.clear()
    with pytest.raises(stored_secrets.StoredSecretError):
        stored_secrets.set_secret(conn, "yt_api_key", "AIzaKey")
    assert _raw(conn, "yt_api_key") is None
    # First-run seeding and the upgrade path must not stop a start over it:
    # they keep the value as it was and report it.
    stored_secrets.set_secret_if_absent(conn, "ntfy_token", "first-run-pw")
    assert _raw(conn, "ntfy_token") == "first-run-pw"
    db.set_setting(conn, "yt_api_key", "AIzaPlain")
    assert stored_secrets.encrypt_stored(conn) == []
    assert _raw(conn, "yt_api_key") == "AIzaPlain"
    assert any("stored unencrypted for now" in m or "stay unencrypted" in m for m in _events(conn))


def test_seeding_never_replaces_a_stored_value(conn):
    stored_secrets.set_secret(conn, "ntfy_token", "kept")
    stored_secrets.set_secret_if_absent(conn, "ntfy_token", "from-env")
    assert stored_secrets.get_secret(conn, "ntfy_token") == "kept"


def test_processes_starting_together_end_up_with_one_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "race.key"))
    seen = []

    def start():
        stored_secrets._create_key(str(tmp_path / "race.key"))
        seen.append((tmp_path / "race.key").read_bytes())

    threads = [threading.Thread(target=start) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(seen)) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["race.key"]  # no temporary files left


def test_the_command_line_reports_state_without_showing_a_value(conn, capsys):
    db.set_setting(conn, "ntfy_token", "plain-pw-value")
    assert stored_secrets.main(["stored_secrets.py", "status"]) == 0
    assert "ntfy_token: plain text" in capsys.readouterr().out
    assert stored_secrets.main(["stored_secrets.py", "encrypt"]) == 0
    out = capsys.readouterr().out
    assert "encrypted: ntfy_token" in out and "ntfy_token: encrypted" in out
    assert stored_secrets.main(["stored_secrets.py", "decrypt"]) == 0
    assert "plain-pw-value" not in capsys.readouterr().out
    assert stored_secrets.main(["stored_secrets.py", "nonsense"]) == 2


# ---- one way in and out ----

def test_the_same_secrets_are_encrypted_at_rest_and_in_backups():
    folders = {key for part in backup.FOLDER_BACKUPS for key in part.secret}  # internal #152
    assert set(stored_secrets.SECRET_SETTINGS) == set(backup.ENCRYPTED_SETTINGS) | folders


def test_no_code_reads_or_writes_a_secret_setting_directly():
    """Every reader would get ciphertext and every writer would store plain
    text. yt_api_key is also reached through yt_policy.API_KEY_SETTING."""
    names = "|".join(list(stored_secrets.SECRET_SETTINGS) + [r"yt_policy\.API_KEY_SETTING", "API_KEY_SETTING"])
    direct = re.compile(rf"""(?:get|set)_setting(?:_if_absent)?\(\s*\w+,\s*(?:["'](?:{names})["']|(?:{names})\b)""")
    offenders = []
    folders = [REPO / folder for folder in ("common", "dashboard", "controller", "proxy", "defaults")]
    folders += [integration_folders.FOLDERS.root / name for name in integration_folders.FOLDERS.names()]
    for folder in folders:
        for path in folder.rglob("*.py"):
            if path.name == "stored_secrets.py":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if direct.search(line):
                    offenders.append(f"{path.relative_to(REPO).as_posix()}:{number}")
    assert offenders == [], "use stored_secrets.get_secret()/set_secret()"


def test_every_image_that_reads_them_has_the_cipher_and_the_key_volume():
    import yaml
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    mounting = sorted(name for name, service in compose["services"].items()
                      if "optigate_secrets:/secrets" in service.get("volumes", []))
    assert mounting == ["controller", "dashboard", "proxy"]
    assert "optigate_secrets" in compose["volumes"]
    # Not the volume the database is on.
    assert stored_secrets.DEFAULT_KEY_PATH.startswith("/secrets/")
    for requirements in ("dashboard/requirements.txt", "controller/requirements.txt"):
        assert re.search(r"^cryptography==", (REPO / requirements).read_text(encoding="utf-8"), re.M)
    assert "python3-cryptography" in (REPO / "proxy" / "Dockerfile").read_text(encoding="utf-8")
    for dockerfile in ("proxy/Dockerfile", "dashboard/Dockerfile", "controller/Dockerfile"):
        assert "chmod 700 /secrets" in (REPO / dockerfile).read_text(encoding="utf-8")
