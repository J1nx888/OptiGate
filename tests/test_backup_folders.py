"""Backups of integration folders (common/backup.py's FolderBackup, internal #152
step A9c): a folder's own tables and settings go in a section of their
own, come back on a restore, and a backup holding a folder this install
doesn't have still restores everything else and says what it left out."""
from __future__ import annotations

import json
import textwrap

import pytest

import backup
import db
import integration_folders
import stored_secrets

BACKUP_PY = '''
    TABLES = ("ex_lists", "ex_items")
    SETTINGS = ("ex_enabled", "ex_client_id", "ex_client_secret", "ex_poll_minutes")
    ENCRYPTED_SETTINGS = ("ex_client_id", "ex_client_secret")
    SECRET_SETTINGS = ("ex_client_secret",)
    EXCLUDED_TABLES = {"ex_cache": "rebuilds itself"}
    EXCLUDED_SETTINGS = {"ex_last_poll": "status, not configuration"}
'''

SCHEMA = '''
    CREATE TABLE IF NOT EXISTS ex_lists (id INTEGER PRIMARY KEY, title TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS ex_items (
        id INTEGER PRIMARY KEY,
        list_id INTEGER NOT NULL REFERENCES ex_lists(id) ON DELETE CASCADE,
        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS ex_cache (id INTEGER PRIMARY KEY, body TEXT);
'''


def _folders(tmp_path, files):
    root = tmp_path / "integrations"
    folder = root / "example"
    folder.mkdir(parents=True)
    (folder / "registry.py").write_text("INTEGRATION = None\n", encoding="utf-8")
    for name, body in files.items():
        (folder / name).write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    return integration_folders.IntegrationFolders(root)


@pytest.fixture
def example(conn, monkeypatch, tmp_path):
    """This install has the made-up `example` folder, its tables created."""
    folders = _folders(tmp_path, {"backup.py": BACKUP_PY})
    monkeypatch.setattr(backup, "FOLDER_BACKUPS", backup._folder_backups(folders))
    monkeypatch.setattr(stored_secrets, "SECRET_SETTINGS", stored_secrets.SECRET_SETTINGS + ("ex_client_secret",))
    conn.executescript(textwrap.dedent(SCHEMA))
    return conn


def _fill(conn):
    conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                 "VALUES ('kid1', 'Kid1', 'h', ?)", (db.now_iso(),))
    user_id = conn.execute("SELECT id FROM users WHERE username = 'kid1'").fetchone()["id"]
    conn.execute("INSERT INTO ex_lists (id, title) VALUES (7, 'Mine')")
    conn.execute("INSERT INTO ex_items (list_id, user_id, name) VALUES (7, ?, 'first')", (user_id,))
    conn.execute("INSERT INTO ex_cache (body) VALUES ('cached')")
    for key, value in (("ex_enabled", "1"), ("ex_poll_minutes", "15"), ("ex_last_poll", "yesterday"),
                       ("ex_client_id", "client-id-123")):
        db.set_setting(conn, key, value)
    stored_secrets.set_secret(conn, "ex_client_secret", "very-secret")
    conn.commit()


def _wipe(conn):
    for table in ("ex_items", "ex_lists", "ex_cache", "users"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM settings WHERE key LIKE 'ex_%'")
    conn.commit()


def _round_trip(data):
    return json.loads(json.dumps(data))


def test_a_folder_section_round_trips_with_its_secrets_only_in_the_envelope(example):
    _fill(example)
    data = _round_trip(backup.export_config(example))
    section = data["integrations"]["example"]
    assert section["name"] == "example"
    assert section["settings"] == {"ex_enabled": "1", "ex_poll_minutes": "15"}
    assert section["tables"]["ex_lists"] == [{"id": 7, "title": "Mine"}]
    assert [row["name"] for row in section["tables"]["ex_items"]] == ["first"]
    assert "ex_cache" not in section["tables"]
    text = json.dumps(data)
    assert "very-secret" not in text and "client-id-123" not in text
    secrets = backup.export_secrets(example)
    assert secrets["ex_client_secret"] == "very-secret" and secrets["ex_client_id"] == "client-id-123"

    _wipe(example)
    backup.restore_config(example, data, secrets)
    assert [dict(r) for r in example.execute("SELECT id, title FROM ex_lists")] == [{"id": 7, "title": "Mine"}]
    assert example.execute("SELECT name FROM ex_items").fetchone()["name"] == "first"
    assert db.get_setting(example, "ex_poll_minutes") == "15"
    assert db.get_setting(example, "ex_last_poll") is None
    # Stored encrypted again, and readable.
    assert stored_secrets.is_encrypted(db.get_setting(example, "ex_client_secret"))
    assert stored_secrets.get_secret(example, "ex_client_secret") == "very-secret"
    assert backup.skipped_integrations(data) == []


def test_a_restored_section_replaces_the_folders_tables_and_settings_whole(example):
    _fill(example)
    data = _round_trip(backup.export_config(example))
    example.execute("INSERT INTO ex_lists (id, title) VALUES (8, 'Added later')")
    db.set_setting(example, "ex_enabled", "1")
    db.set_setting(example, "ex_poll_minutes", "60")
    del data["integrations"]["example"]["settings"]["ex_enabled"]
    example.commit()
    backup.restore_config(example, data)
    assert [r["id"] for r in example.execute("SELECT id FROM ex_lists")] == [7]
    assert db.get_setting(example, "ex_poll_minutes") == "15"
    # Not in the section: not set, so the switch is off.
    assert db.get_setting(example, "ex_enabled") is None
    # What isn't configuration is left alone, and so are the secrets
    # without an envelope.
    assert example.execute("SELECT body FROM ex_cache").fetchone()["body"] == "cached"
    assert db.get_setting(example, "ex_last_poll") == "yesterday"
    assert stored_secrets.get_secret(example, "ex_client_secret") == "very-secret"


def test_a_backup_without_the_section_leaves_the_folder_as_it_is(example):
    _fill(example)
    data = _round_trip(backup.export_config(example))
    del data["integrations"]
    backup.restore_config(example, data)
    assert [r["id"] for r in example.execute("SELECT id FROM ex_lists")] == [7]
    assert db.get_setting(example, "ex_poll_minutes") == "15"
    # ...apart from rows that hang from users, which a restore replaces.
    assert example.execute("SELECT COUNT(*) AS c FROM ex_items").fetchone()["c"] == 0


def test_a_section_missing_a_newer_table_leaves_that_table(example):
    _fill(example)
    data = _round_trip(backup.export_config(example))
    del data["integrations"]["example"]["tables"]["ex_items"]
    backup.restore_config(example, data)
    assert example.execute("SELECT COUNT(*) AS c FROM ex_lists").fetchone()["c"] == 1


@pytest.mark.parametrize("damage", [
    lambda d: d.__setitem__("integrations", []),
    lambda d: d["integrations"].__setitem__("example", "nope"),
    lambda d: d["integrations"]["example"].__setitem__("tables", []),
    lambda d: d["integrations"]["example"]["tables"].__setitem__("ex_lists", {"id": 1}),
    lambda d: d["integrations"]["example"]["tables"].__setitem__("ex_lists", [{"id": 9, "not_a_column": 1}]),
    lambda d: d["integrations"]["example"]["tables"]["ex_lists"].append({"id": 9}),
])
def test_a_malformed_section_restores_nothing(example, damage):
    _fill(example)
    data = _round_trip(backup.export_config(example))
    damage(data)
    db.set_setting(example, "ex_poll_minutes", "99")
    with pytest.raises(backup.RestoreError):
        backup.restore_config(example, data)
    assert db.get_setting(example, "ex_poll_minutes") == "99"
    assert example.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 1


def test_a_folder_this_install_lacks_is_skipped_and_named_and_the_rest_restores(example, monkeypatch):
    _fill(example)
    data = _round_trip(backup.export_config(example))
    data["integrations"]["example"]["name"] = "Example"
    data["integration_people"].append({"integration": "gone", "user_id": 1})
    monkeypatch.setattr(backup, "FOLDER_BACKUPS", ())
    _wipe(example)
    assert backup.skipped_integrations(data) == ["Example", "gone"]
    backup.restore_config(example, data)
    assert example.execute("SELECT username FROM users").fetchone()["username"] == "kid1"
    assert example.execute("SELECT COUNT(*) AS c FROM ex_lists").fetchone()["c"] == 0
    assert db.get_setting(example, "ex_poll_minutes") is None


def test_with_no_folder_the_export_is_as_before(conn, monkeypatch):
    monkeypatch.setattr(backup, "FOLDER_BACKUPS", backup._folder_backups(integration_folders.IntegrationFolders(None)))
    assert backup.FOLDER_BACKUPS == ()
    assert "integrations" not in backup.export_config(conn)


@pytest.mark.parametrize("body, problem", [
    ('SETTINGS = ("a",)\nENCRYPTED_SETTINGS = ("b",)\n', "must be in SETTINGS"),
    ('SETTINGS = ("a",)\nENCRYPTED_SETTINGS = ("a",)\nSECRET_SETTINGS = ("c",)\n',
     "must be in ENCRYPTED_SETTINGS or EXCLUDED_SETTINGS"),
    ('SETTINGS = ("a",)\nHASHED_SETTINGS = ("a",)\nENCRYPTED_SETTINGS = ("a",)\n', "can't also be encrypted"),
    ('TABLES = ("t",)\nEXCLUDED_TABLES = {"t": "why"}\n', "are backed up"),
    ('TABLES = ("users",)\n', "already decided elsewhere"),
    ('SETTINGS = ("yt_enabled",)\n', "already decided elsewhere"),
])
def test_a_folder_that_decides_a_name_twice_is_refused(tmp_path, body, problem):
    with pytest.raises(ValueError, match=problem):
        backup._folder_backups(_folders(tmp_path, {"backup.py": body}))


def test_a_secret_a_backup_leaves_out_is_still_a_secret(tmp_path):
    body = 'SECRET_SETTINGS = ("ex_token",)\nEXCLUDED_SETTINGS = {"ex_token": "fetched again"}\n'
    (part,) = backup._folder_backups(_folders(tmp_path, {"backup.py": body}))
    assert part.secret == ("ex_token",) and part.encrypted == ()


def test_a_folders_secrets_are_stored_encrypted(tmp_path, monkeypatch):
    """stored_secrets reads each folder's SECRET_SETTINGS at import."""
    import importlib
    monkeypatch.setattr(integration_folders, "FOLDERS", _folders(tmp_path, {"backup.py": BACKUP_PY}))
    try:
        assert importlib.reload(stored_secrets).SECRET_SETTINGS == ("yt_api_key", "kids_alerts_vapid_key",
                                                                     "tunnel_box_key", "ntfy_topic", "ntfy_token",
                                                                     "ddns_token", "ex_client_secret")
    finally:
        monkeypatch.undo()
        importlib.reload(stored_secrets)
