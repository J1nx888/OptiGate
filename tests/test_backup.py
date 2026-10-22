"""common/backup.py: configuration export/import (backup/restore) -- the
mechanism for wiping and redeploying the production box clean without
losing anything.
"""
from __future__ import annotations

import db
import backup
import stored_secrets


def _add_user(conn, username="kid1"):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
        (username, username.title(), "hash123", db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()["id"]


def _add_domain(conn, pattern="example\\.com", is_global=0):
    conn.execute(
        "INSERT INTO domains (pattern, mode, is_global, created_at) VALUES (?, 'splice', ?, ?)",
        (pattern, is_global, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT id FROM domains WHERE pattern = ?", (pattern,)).fetchone()["id"]


def _add_category(conn, name="Adult", subscription_url=None):
    conn.execute(
        "INSERT INTO categories (name, subscription_url, created_at) VALUES (?, ?, ?)",
        (name, subscription_url, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT id FROM categories WHERE name = ?", (name,)).fetchone()["id"]


# --------------------------------------------------------------- export

def test_export_has_the_expected_top_level_shape(conn):
    data = backup.export_config(conn)
    assert data["format_version"] == backup.FORMAT_VERSION
    assert isinstance(data["settings"], dict)
    for table in ("users", "devices", "domains", "categories", "schedules", "category_domains"):
        assert table in data
        assert isinstance(data[table], list)


def test_export_only_includes_allowlisted_settings(conn):
    db.set_setting(conn, "admin_username", "admin")
    db.set_setting(conn, "secret_key", "super-secret-flask-key")
    db.set_setting(conn, "cr_resolver_last_error", "some diagnostic noise")

    data = backup.export_config(conn)

    assert data["settings"].get("admin_username") == "admin"
    assert "secret_key" not in data["settings"]
    assert "cr_resolver_last_error" not in data["settings"]


def test_export_includes_network_sweep_config_but_not_its_status(conn):
    """network_sweep_enabled/_interval_minutes are real admin
    configuration -- included. network_sweep_last_run_at/
    _last_host_count are controller/network_sweep.py's own diagnostic
    status (for the Settings page's live display) -- excluded, same
    reasoning as cr_resolver_last_error above: restoring a "last ran"
    timestamp from a different box onto a fresh install would just be
    misleading."""
    db.set_setting(conn, "network_sweep_enabled", "0")
    db.set_setting(conn, "network_sweep_interval_minutes", "30")
    db.set_setting(conn, "network_sweep_last_run_at", "2026-09-09T03:00:00Z")
    db.set_setting(conn, "network_sweep_last_host_count", "254")

    data = backup.export_config(conn)

    assert data["settings"].get("network_sweep_enabled") == "0"
    assert data["settings"].get("network_sweep_interval_minutes") == "30"
    assert "network_sweep_last_run_at" not in data["settings"]
    assert "network_sweep_last_host_count" not in data["settings"]


def test_export_includes_manual_category_domains_but_not_subscription(conn):
    category_id = _add_category(conn, subscription_url="https://example.com/list.txt")
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (category_id, "manual-added\\.example", db.now_iso()),
    )
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'subscription', ?)",
        (category_id, "from-subscription\\.example", db.now_iso()),
    )
    conn.commit()

    data = backup.export_config(conn)

    patterns = {row["pattern"] for row in data["category_domains"]}
    assert "manual-added\\.example" in patterns
    assert "from-subscription\\.example" not in patterns


def test_export_excludes_operational_and_historical_tables(conn):
    """access_log/system_events/device_bindings never appear in a
    backup -- they're not configuration (see backup.py's own docstring)."""
    data = backup.export_config(conn)
    for table in ("access_log", "system_events", "device_bindings", "network_events", "series_cache"):
        assert table not in data


# --------------------------------------------------------------- restore

def test_restore_recreates_data_with_foreign_keys_intact(conn):
    user_id = _add_user(conn)
    domain_id = _add_domain(conn)
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user_id, domain_id))
    conn.commit()
    data = backup.export_config(conn)

    # Wipe everything (simulating a fresh install) before restoring.
    for table in ("users", "groups", "devices", "domains", "categories", "schedules"):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0

    backup.restore_config(conn, data)

    restored_user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    assert restored_user["username"] == "kid1"
    restored_domain = conn.execute("SELECT * FROM domains WHERE id = ?", (domain_id,)).fetchone()
    assert restored_domain["pattern"] == "example\\.com"
    link = conn.execute(
        "SELECT * FROM user_domains WHERE user_id = ? AND domain_id = ?", (user_id, domain_id)
    ).fetchone()
    assert link is not None


def test_restore_is_a_full_replace_not_a_merge(conn):
    """Data present on the TARGET but not in the backup must be gone
    afterward -- restore returns to exactly the snapshot, it doesn't
    merge with whatever was already there."""
    data = backup.export_config(conn)  # an empty snapshot

    _add_user(conn, "should-be-wiped")
    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 1

    backup.restore_config(conn, data)

    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0


def test_restore_leaves_operational_tables_untouched(conn):
    user_id = _add_user(conn)
    conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, allowed) VALUES (?, ?, 'kid1', 'example.com', 1)",
        (db.now_iso(), user_id),
    )
    conn.execute(
        "INSERT INTO system_events (ts, source, severity, message) VALUES (?, 'test', 'error', 'boom')",
        (db.now_iso(),),
    )
    conn.commit()
    data = backup.export_config(conn)

    backup.restore_config(conn, data)

    assert conn.execute("SELECT COUNT(*) AS c FROM access_log").fetchone()["c"] == 1
    assert conn.execute("SELECT COUNT(*) AS c FROM system_events").fetchone()["c"] == 1


def test_restore_relinks_device_bindings_to_the_restored_devices(conn):
    """internal #40: restore deletes and re-inserts `devices`, which orphans
    every device_bindings row (ON DELETE SET NULL). They must be
    re-attached by MAC, or every intercepted IP is classified PREAUTH."""
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, ignored, created_at) VALUES ('aa:bb:cc:00:00:01', 1, ?)",
        (db.now_iso(),),
    ).lastrowid
    now = db.now_iso()
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source) "
        "VALUES (?, 'aa:bb:cc:00:00:01', '192.168.1.40', ?, ?, 'rtnetlink')",
        (device_id, now, now),
    )
    conn.commit()
    data = backup.export_config(conn)

    backup.restore_config(conn, data)

    row = conn.execute(
        "SELECT b.device_id, d.ignored FROM device_bindings b JOIN devices d ON d.id = b.device_id "
        "WHERE b.ipv4_address = '192.168.1.40'"
    ).fetchone()
    assert row is not None, "the binding must point at the restored device, not NULL"
    assert row["ignored"] == 1


def test_restore_upserts_settings_without_wiping_non_allowlisted_keys(conn):
    db.set_setting(conn, "secret_key", "keep-me")
    data = backup.export_config(conn)  # secret_key never makes it into the export

    backup.restore_config(conn, data)

    assert db.get_setting(conn, "secret_key") == "keep-me"


def test_restore_rejects_wrong_format_version_without_touching_data(conn):
    _add_user(conn, "should-survive")
    bad_data = backup.export_config(conn)
    bad_data["format_version"] = 999

    try:
        backup.restore_config(conn, bad_data)
        assert False, "expected RestoreError"
    except backup.RestoreError:
        pass

    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 1


def test_restore_rejects_a_backup_missing_a_required_table_key(conn):
    data = backup.export_config(conn)
    del data["devices"]

    try:
        backup.restore_config(conn, data)
        assert False, "expected RestoreError"
    except backup.RestoreError:
        pass


def test_restore_rejects_a_non_dict_payload(conn):
    try:
        backup.restore_config(conn, ["not", "a", "dict"])
        assert False, "expected RestoreError"
    except backup.RestoreError:
        pass


# ------------------------------------- coverage: every piece of config (2026-09-24)

def _schema_tables():
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "common" / "db.py").read_text(encoding="utf-8")
    return set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", src))


def _setting_keys_used_in_code():
    """Every settings key the code reads or writes: literal keys passed to
    get_/set_setting, plus module constants holding one."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    keys = set()
    for folder in ("common", "dashboard", "controller", "proxy", "defaults"):
        for f in (root / folder).glob("*.py"):
            src = f.read_text(encoding="utf-8")
            keys.update(re.findall(r"(?:get|set)_setting(?:_if_absent)?\(\s*\w+,\s*[\"']([a-z0-9_]+)[\"']", src))
            keys.update(re.findall(r"^_*[A-Z_]*(?:SETTING|_KEY)[A-Z_]* = [\"']([a-z0-9_]+)[\"']", src, re.M))
            keys.update(re.findall(r"settings WHERE key = '([a-z0-9_]+)'", src))
    return keys


def test_every_table_is_backed_up_or_deliberately_excluded():
    backed_up = set(backup._ALL_TABLES)
    decided = backed_up | set(backup.EXCLUDED_TABLES)
    assert _schema_tables() - decided == set(), "new table: add it to the backup or to EXCLUDED_TABLES"
    assert backed_up & set(backup.EXCLUDED_TABLES) == set()


def test_every_setting_is_backed_up_or_deliberately_excluded():
    decided = set(backup.SETTINGS_ALLOWLIST) | set(backup.EXCLUDED_SETTINGS)
    assert _setting_keys_used_in_code() - decided == set(), "new setting: allowlist it or add it to EXCLUDED_SETTINGS"
    assert set(backup.SETTINGS_ALLOWLIST) & set(backup.EXCLUDED_SETTINGS) == set()


# ------------------------------------------------ secrets (internal #176)

def test_every_credential_setting_declares_how_a_backup_protects_it():
    """A new integration's key, token or password can't be allowlisted
    without deciding: hashed (only ever checked) or encrypted (presented to
    another service)."""
    import re
    looks_secret = re.compile(r"password|passwd|secret|token|credential|api_key|private|(^|_)key($|_)")
    classified = set(backup.HASHED_SETTINGS) | set(backup.ENCRYPTED_SETTINGS)
    unclassified = {k for k in backup.SETTINGS_ALLOWLIST if looks_secret.search(k)} - classified
    assert unclassified == set(), "credential setting: add it to HASHED_SETTINGS or ENCRYPTED_SETTINGS"
    assert classified <= set(backup.SETTINGS_ALLOWLIST)
    assert set(backup.HASHED_SETTINGS) & set(backup.ENCRYPTED_SETTINGS) == set()
    # The ones known today, so emptying a list can't pass silently.
    assert {"adguard_password", "yt_api_key"} <= set(backup.ENCRYPTED_SETTINGS)
    assert "admin_password_hash" in backup.HASHED_SETTINGS


def _set_secrets(conn):
    db.set_setting(conn, "adguard_username", "optigate-api")
    db.set_setting(conn, "adguard_password", "adguard-secret-pw")
    db.set_setting(conn, "yt_api_key", "AIzaSECRETKEY")
    db.set_setting(conn, "admin_password_hash", "pbkdf2_sha256$1$aa$bb")


def test_the_export_carries_no_usable_secret(conn):
    import json
    _set_secrets(conn)
    data = backup.export_config(conn)
    text = json.dumps(data)
    assert "adguard-secret-pw" not in text and "AIzaSECRETKEY" not in text
    assert not set(backup.ENCRYPTED_SETTINGS) & set(data["settings"])
    # A hash stays: a restore must keep the login working.
    assert data["settings"]["admin_password_hash"] == "pbkdf2_sha256$1$aa$bb"
    assert backup.export_secrets(conn) == {
        "adguard_username": "optigate-api", "adguard_password": "adguard-secret-pw", "yt_api_key": "AIzaSECRETKEY",
    }


def test_restore_without_secrets_keeps_this_installs_own(conn):
    _set_secrets(conn)
    data = backup.export_config(conn)
    db.set_setting(conn, "adguard_password", "this-install")
    db.set_setting(conn, "yt_api_key", "this-install-key")
    backup.restore_config(conn, data)
    assert stored_secrets.get_secret(conn, "adguard_password") == "this-install"
    assert stored_secrets.get_secret(conn, "yt_api_key") == "this-install-key"


def test_restore_with_secrets_puts_them_back(conn):
    _set_secrets(conn)
    data, secrets = backup.export_config(conn), backup.export_secrets(conn)
    conn.execute("DELETE FROM settings WHERE key IN ('adguard_username', 'adguard_password', 'yt_api_key')")
    backup.restore_config(conn, data, {**secrets, "secret_key": "must-not-be-written", "ui_default": "spa"})
    assert stored_secrets.get_secret(conn, "adguard_password") == "adguard-secret-pw"
    assert stored_secrets.get_secret(conn, "yt_api_key") == "AIzaSECRETKEY"
    # Only the encrypted-class keys are taken from the secrets.
    assert db.get_setting(conn, "secret_key") != "must-not-be-written"
    assert db.get_setting(conn, "ui_default", "legacy") != "spa"


def test_malformed_secrets_are_refused_before_anything_changes(conn):
    import pytest
    _add_user(conn)
    data = backup.export_config(conn)
    for bad in (["adguard_password"], {"adguard_password": 5}):
        with pytest.raises(backup.RestoreError):
            backup.restore_config(conn, data, bad)
    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 1


def test_a_secret_written_into_a_version_7_config_is_ignored(conn):
    _set_secrets(conn)
    data = backup.export_config(conn)
    data["settings"]["adguard_password"] = "smuggled"
    backup.restore_config(conn, data)
    assert stored_secrets.get_secret(conn, "adguard_password") == "adguard-secret-pw"
    assert not backup.has_unprotected_secrets(data)


def test_a_version_6_backup_still_restores_its_plain_secrets_and_is_flagged(conn):
    data = backup.export_config(conn)
    data["format_version"] = 6
    data["settings"].update(adguard_username="old", adguard_password="old-pw", yt_api_key="old-key")
    assert backup.has_unprotected_secrets(data)
    backup.restore_config(conn, data)
    assert stored_secrets.get_secret(conn, "adguard_password") == "old-pw"
    assert stored_secrets.get_secret(conn, "yt_api_key") == "old-key"
    # A username by itself is not a secret.
    del data["settings"]["adguard_password"], data["settings"]["yt_api_key"]
    assert not backup.has_unprotected_secrets(data)
    assert not backup.has_unprotected_secrets("not a backup")


def test_the_admin_toggles_found_missing_are_now_backed_up(conn):
    for key in ("arp_stall_detector_enabled", "show_region_specific_categories", "deleted_category_names"):
        db.set_setting(conn, key, "x")
    exported = backup.export_config(conn)["settings"]
    assert {k: exported[k] for k in ("arp_stall_detector_enabled", "show_region_specific_categories", "deleted_category_names")} == {
        "arp_stall_detector_enabled": "x", "show_region_specific_categories": "x", "deleted_category_names": "x"}


# ------------------------------------------------- Global Always Allow round trip

def _add_device(conn, mac):
    return conn.execute(
        "INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (mac, db.now_iso())
    ).lastrowid


def _add_user_group(conn, name):
    return conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, db.now_iso())).lastrowid


def _allowlist_state(conn):
    tables = backup._ALLOWLIST_TABLES + backup._ALLOWLIST_SCOPE_TABLES
    return {t: sorted(tuple(r) for r in conn.execute(f"SELECT * FROM {t}")) for t in tables}


def _seed_allowlist(conn):
    import allowlist_groups as ag
    kid = _add_user(conn, "jordan")
    family = _add_user_group(conn, "Family")
    tablet = _add_device(conn, "aa:bb:cc:00:00:01")
    messenger = ag.create_group(conn, "Messenger Kids", ag.Scope(False, user_ids=frozenset({kid})))
    for pattern in (r"messenger\.com", r"[a-z0-9_-]*\.fbcdn\.net"):
        entry = conn.execute(
            "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)", (pattern, db.now_iso())
        ).lastrowid
        ag.add_to_group(conn, entry, messenger)
    loose = conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, note, created_at) VALUES ('bark\\.us', 0, 'Bark', ?)",
        (db.now_iso(),),
    ).lastrowid
    conn.execute("INSERT INTO group_adguard_allowlist (group_id, allowlist_id) VALUES (?, ?)", (family, loose))
    conn.execute("INSERT INTO device_adguard_allowlist (device_id, allowlist_id) VALUES (?, ?)", (tablet, loose))
    conn.commit()
    return kid, family, tablet


def test_global_always_allow_and_its_groups_round_trip(conn):
    _seed_allowlist(conn)
    before = _allowlist_state(conn)
    data = backup.export_config(conn)

    conn.execute("DELETE FROM adguard_allowlist")
    conn.execute("DELETE FROM allowlist_groups")
    conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES ('added\\.after\\.backup', 1, ?)",
        (db.now_iso(),),
    )
    conn.commit()
    backup.restore_config(conn, data)

    assert _allowlist_state(conn) == before


def test_a_backup_survives_json_and_restores_on_a_fresh_install(conn, tmp_path, monkeypatch):
    import json
    _seed_allowlist(conn)
    before = _allowlist_state(conn)
    data = json.loads(json.dumps(backup.export_config(conn)))

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fresh.db")
    fresh = db.get_conn()
    db.init_db(fresh)
    backup.restore_config(fresh, data)

    assert _allowlist_state(fresh) == before
    fresh.close()


def _as_version_1(data):
    old = {k: v for k, v in data.items() if k not in backup._ALLOWLIST_TABLES + backup._ALLOWLIST_SCOPE_TABLES}
    old["format_version"] = 1
    return old


def test_a_version_1_backup_leaves_global_always_allow_in_place(conn):
    kid, family, tablet = _seed_allowlist(conn)
    before = _allowlist_state(conn)
    old_backup = _as_version_1(backup.export_config(conn))

    backup.restore_config(conn, old_backup)

    # Same users/groups/devices restored with the same ids, so every grant survives.
    assert _allowlist_state(conn) == before


def test_a_version_1_backup_drops_only_grants_whose_target_it_does_not_restore(conn):
    kid, family, tablet = _seed_allowlist(conn)
    old_backup = _as_version_1(backup.export_config(conn))
    old_backup["devices"] = []  # this backup predates the tablet

    backup.restore_config(conn, old_backup)

    assert conn.execute("SELECT COUNT(*) FROM device_adguard_allowlist").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM group_adguard_allowlist").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM user_allowlist_groups WHERE user_id = ?", (kid,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM adguard_allowlist").fetchone()[0] == 3



def test_a_version_1_backup_keeps_grants_with_the_same_person_not_the_same_id(conn):
    """The backup's ids can belong to different people than this install's
    (a user deleted and re-created, or another install): a kept grant
    follows the username/group name/MAC, never the number."""
    kid, family, tablet = _seed_allowlist(conn)
    old_backup = _as_version_1(backup.export_config(conn))
    by_id = {u["id"]: u for u in old_backup["users"]}
    jordan = dict(by_id[kid])
    # In the backup, the id jordan has today belongs to someone else, and
    # jordan has another id.
    old_backup["users"] = [dict(jordan, username="sam", display_name="Sam"), dict(jordan, id=kid + 100)]

    backup.restore_config(conn, old_backup)

    granted = {
        r[0] for r in conn.execute(
            "SELECT u.username FROM user_allowlist_groups g JOIN users u ON u.id = g.user_id"
        )
    }
    assert granted == {"jordan"}

def test_a_version_2_backup_missing_the_allowlist_section_is_rejected(conn):
    import pytest
    data = backup.export_config(conn)
    del data["adguard_allowlist"]
    with pytest.raises(backup.RestoreError):
        backup.restore_config(conn, data)


def test_restore_rejects_a_schedule_with_an_invalid_time_zone_or_time(conn):
    """internal #51: such a row makes schedule_eval raise, which stopped every
    AdGuard sync cycle and froze its rules. Rejected before any write."""
    import pytest
    data = backup.export_config(conn)
    good = {"id": 1, "name": "Bedtime", "time_zone": "America/New_York", "lockout_all": 1, "is_global": 1,
            "created_at": db.now_iso()}
    window = {"schedule_id": 1, "days_of_week": "mon", "start_time": "21:00", "end_time": "06:00"}
    for bad_schedule, bad_window in (
        ({"time_zone": "Mars/Olympus"}, {}), ({}, {"start_time": "9pm"}), ({}, {"end_time": "25:00"}),
    ):
        data["schedules"] = [{**good, **bad_schedule}]
        data["schedule_windows"] = [{**window, **bad_window}]
        with pytest.raises(backup.RestoreError, match="Bedtime"):
            backup.restore_config(conn, data)


def _legacy_schedule(**overrides):
    row = {"id": 7, "name": "Bedtime", "days_of_week": "mon,tue", "start_time": "21:00", "end_time": "06:00",
           "time_zone": "America/Chicago", "lockout_all": 1, "is_global": 1, "is_mode": 0,
           "created_at": db.now_iso()}
    row.update(overrides)
    return row


def test_a_version_2_backup_restores_each_schedules_window(conn):
    """internal #29: version 1/2 backups keep the window in the schedule row."""
    data = backup.export_config(conn)
    data["format_version"] = 2
    del data["schedule_windows"]
    data["schedules"] = [_legacy_schedule()]

    backup.restore_config(conn, data)

    schedule = conn.execute("SELECT * FROM schedules WHERE id = 7").fetchone()
    assert schedule["name"] == "Bedtime" and schedule["time_zone"] == "America/Chicago"
    windows = [tuple(r) for r in conn.execute(
        "SELECT schedule_id, days_of_week, start_time, end_time FROM schedule_windows"
    )]
    assert windows == [(7, "mon,tue", "21:00", "06:00")]


def test_a_version_2_backup_with_a_bad_window_time_is_rejected(conn):
    import pytest
    data = backup.export_config(conn)
    data["format_version"] = 2
    del data["schedule_windows"]
    data["schedules"] = [_legacy_schedule(start_time="9pm")]
    with pytest.raises(backup.RestoreError, match="Bedtime"):
        backup.restore_config(conn, data)


def test_several_windows_round_trip(conn):
    conn.execute(
        "INSERT INTO schedules (id, name, time_zone, created_at) VALUES (3, 'Free Time', 'UTC', ?)", (db.now_iso(),)
    )
    conn.executemany(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (3, ?, ?, ?)",
        [("mon,tue,wed,thu", "15:00", "20:30"), ("sat", "07:00", "21:30")],
    )
    conn.commit()
    data = backup.export_config(conn)
    conn.execute("DELETE FROM schedules")
    backup.restore_config(conn, data)
    windows = {tuple(r) for r in conn.execute("SELECT days_of_week, start_time, end_time FROM schedule_windows")}
    assert windows == {("mon,tue,wed,thu", "15:00", "20:30"), ("sat", "07:00", "21:30")}


def test_restore_rejects_a_column_name_that_is_not_a_real_column(conn):
    """internal #109: column names from the uploaded JSON went straight into the
    INSERT's SQL text."""
    import pytest
    _add_user(conn)
    conn.commit()
    data = backup.export_config(conn)
    data["users"][0]["id) VALUES (1); DROP TABLE users; --"] = 1

    with pytest.raises(backup.RestoreError, match="unknown column"):
        backup.restore_config(conn, data)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


# ---- integration switches (internal #172): format 8 carries them ----

import copy
import json

import pytest

ROOTS = ("users", "groups", "devices", "domains", "categories", "schedules")


def _crunchyroll_on(conn, *user_ids):
    import integration_switch
    with db.transaction(conn):
        integration_switch.set_enabled(conn, "crunchyroll", True)
        for user_id in user_ids:
            integration_switch.set_person(conn, "crunchyroll", user_id, True)


def _crunchyroll_off(conn):
    import integration_switch
    with db.transaction(conn):
        integration_switch.set_enabled(conn, "crunchyroll", False)


def _crunchyroll_state(conn):
    import integration_registry
    return (
        integration_registry.enabled(conn, "crunchyroll"),
        [r["username"] for r in conn.execute(
            "SELECT u.username FROM integration_people p JOIN users u ON u.id = p.user_id "
            "WHERE p.integration = 'crunchyroll' ORDER BY u.username")],
        conn.execute("SELECT COUNT(*) AS c FROM domains WHERE kind = 'crunchyroll'").fetchone()["c"],
    )


def _clean_install(conn):
    """What a new box has: nobody, nothing, every integration off."""
    for table in ROOTS:
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM integration_stash")
    db.set_setting(conn, "crunchyroll_enabled", "0")
    db.set_setting(conn, "yt_enabled", "0")
    conn.commit()
    assert _crunchyroll_state(conn) == (False, [], 0)


def _as_format_7(data):
    """The same backup as the release before format 8 wrote it."""
    data = copy.deepcopy(data)
    data["format_version"] = 7
    del data["integration_people"], data["integration_stash"]
    data["settings"].pop("crunchyroll_enabled", None)
    return data


def _stash_count(conn):
    return conn.execute("SELECT COUNT(*) AS c FROM integration_stash").fetchone()["c"]


def test_format_8_restores_the_switch_and_exactly_who_it_was_on_for(conn):
    """On at backup, restored on a clean install."""
    watcher = _add_user(conn, "watcher")
    _add_user(conn, "other")
    _crunchyroll_on(conn, watcher)
    conn.execute("UPDATE domains SET note = 'edited' WHERE kind = 'crunchyroll'")
    data = json.loads(json.dumps(backup.export_config(conn)))  # as it comes out of a file
    assert data["settings"]["crunchyroll_enabled"] == "1"
    assert data["integration_stash"] == []

    _clean_install(conn)
    backup.restore_config(conn, data)

    # Not "everyone", as an older backup has to assume: the people chosen.
    assert _crunchyroll_state(conn) == (True, ["watcher"], 1)
    assert conn.execute("SELECT note FROM domains WHERE kind = 'crunchyroll'").fetchone()["note"] == "edited"
    assert _stash_count(conn) == 0


def test_format_8_restores_a_switched_off_integration_with_what_it_had_put_away(conn):
    """Off at backup, restored on a clean install, then switched on."""
    kid = _add_user(conn)
    _crunchyroll_on(conn, kid)
    conn.execute("UPDATE domains SET note = 'edited' WHERE kind = 'crunchyroll'")
    domain_id = conn.execute("SELECT id FROM domains WHERE mode = 'trusted' AND protected = 1").fetchone()["id"]
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (kid, domain_id))
    live_rows = conn.execute("SELECT COUNT(*) AS c FROM domains WHERE protected = 1").fetchone()["c"]
    _crunchyroll_off(conn)
    data = json.loads(json.dumps(backup.export_config(conn)))
    assert data["settings"]["crunchyroll_enabled"] == "0"
    # Readable in the file, and no live row.
    assert len(data["integration_stash"][0]["data"]["domains"]) == live_rows
    assert not any(d["kind"] == "crunchyroll" for d in data["domains"])

    _clean_install(conn)
    backup.restore_config(conn, data)

    # Off is identical to never installed; the person's switch is remembered.
    assert _crunchyroll_state(conn) == (False, ["kid1"], 0)
    assert conn.execute("SELECT COUNT(*) AS c FROM domains WHERE protected = 1").fetchone()["c"] == 0
    assert _stash_count(conn) == 1

    _crunchyroll_on(conn)
    assert _crunchyroll_state(conn) == (True, ["kid1"], 1)
    assert conn.execute("SELECT note FROM domains WHERE kind = 'crunchyroll'").fetchone()["note"] == "edited"
    assert conn.execute("SELECT COUNT(*) AS c FROM domains WHERE protected = 1").fetchone()["c"] == live_rows
    assert conn.execute(
        "SELECT COUNT(*) AS c FROM user_domains ud JOIN domains d ON d.id = ud.domain_id WHERE d.mode = 'trusted'"
    ).fetchone()["c"] == 1
    assert _stash_count(conn) == 0


def test_format_8_switched_off_backup_wins_where_it_is_on(conn):
    kid = _add_user(conn)
    _crunchyroll_on(conn, kid)
    _crunchyroll_off(conn)
    data = backup.export_config(conn)

    _crunchyroll_on(conn)
    conn.execute("UPDATE domains SET note = 'changed since' WHERE kind = 'crunchyroll'")
    backup.restore_config(conn, data)

    assert _crunchyroll_state(conn) == (False, ["kid1"], 0)
    # The stash is the backup's, not what was live here a moment ago.
    stash = json.loads(conn.execute("SELECT data FROM integration_stash").fetchone()["data"])
    assert [d["note"] for d in stash["domains"] if d["kind"] == "crunchyroll"] != ["changed since"]


def test_format_8_switched_on_backup_replaces_this_installs_stash(conn):
    _add_user(conn)
    _crunchyroll_on(conn)
    data = backup.export_config(conn)
    _crunchyroll_off(conn)
    assert _stash_count(conn) == 1
    backup.restore_config(conn, data)
    assert _crunchyroll_state(conn)[0] is True and _crunchyroll_state(conn)[2] == 1
    assert _stash_count(conn) == 0


def test_format_8_rows_always_match_the_switch_after_a_restore(conn):
    """A file edited by hand to say "off" while it still holds the rows:
    the rows are put away, not left live behind a switch that says off."""
    _add_user(conn)
    _crunchyroll_on(conn)
    data = backup.export_config(conn)
    data["settings"]["crunchyroll_enabled"] = "0"
    backup.restore_config(conn, data)
    assert _crunchyroll_state(conn)[0] is False
    assert conn.execute("SELECT COUNT(*) AS c FROM domains WHERE protected = 1").fetchone()["c"] == 0
    assert _stash_count(conn) == 1

    # And one that doesn't name the switch at all is off.
    _crunchyroll_on(conn)
    data = backup.export_config(conn)
    del data["settings"]["crunchyroll_enabled"]
    backup.restore_config(conn, data)
    assert _crunchyroll_state(conn)[0] is False


@pytest.mark.parametrize("damage", [
    lambda stash: stash.update(data="not a document"),
    lambda stash: stash["data"].update(version=99),
    lambda stash: stash["data"].update(domains="x"),
    lambda stash: stash["data"]["domains"][0].pop("mode"),
    lambda stash: stash["data"]["domains"][0].update(mode="open"),
    lambda stash: stash["data"]["domains"][0].update(paths=[1]),
    lambda stash: stash["data"]["domains"][0].update(users="everyone"),
    lambda stash: stash.update(integration="youtube"),
])
def test_format_8_refuses_a_stash_it_could_not_put_back(conn, damage):
    """A stash is only read when the integration is switched on, maybe
    months later. A bad one fails the restore instead, with nothing changed."""
    _add_user(conn)
    _crunchyroll_on(conn)
    _crunchyroll_off(conn)
    data = json.loads(json.dumps(backup.export_config(conn)))
    damage(data["integration_stash"][0])
    with pytest.raises(backup.RestoreError, match="put away"):
        backup.restore_config(conn, data)
    with pytest.raises(backup.RestoreError):
        backup.switch_changes(conn, data)
    assert _stash_count(conn) == 1 and conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 1


def test_format_8_drops_rows_for_an_integration_this_version_does_not_have(conn):
    kid = _add_user(conn)
    data = backup.export_config(conn)
    data["integration_people"].append({"integration": "holodeck", "user_id": kid})
    data["integration_stash"].append({"integration": "holodeck", "data": {"anything": 1}, "stashed_at": "x"})
    backup.restore_config(conn, data)
    assert conn.execute("SELECT COUNT(*) AS c FROM integration_people").fetchone()["c"] == 0
    assert _stash_count(conn) == 0


# ---- a backup from before format 8 (it carries no switch) ----

def test_an_older_backup_made_with_crunchyroll_on_restores_it_switched_on(conn):
    """The disaster-recovery case: a clean install starts with it off; the
    restore brings back a working integration."""
    watcher = _add_user(conn, "watcher")
    _add_user(conn, "other")
    conn.execute("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Show')", (watcher,))
    _crunchyroll_on(conn, watcher)
    conn.execute("UPDATE domains SET note = 'edited' WHERE kind = 'crunchyroll'")
    data = _as_format_7(backup.export_config(conn))

    _clean_install(conn)
    backup.restore_config(conn, data)

    # On, with its rows, for everyone: who was switched on is not in such a
    # backup, and nobody may be left unrestricted.
    assert _crunchyroll_state(conn) == (True, ["other", "watcher"], 1)
    assert conn.execute("SELECT note FROM domains WHERE kind = 'crunchyroll'").fetchone()["note"] == "edited"
    assert _stash_count(conn) == 0


def test_restoring_an_older_backup_over_the_same_install_keeps_who_was_switched_on(conn):
    watcher, managed = _add_user(conn, "watcher"), _add_user(conn, "managed")
    conn.execute("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Show')", (watcher,))
    _crunchyroll_on(conn, managed)
    data = _as_format_7(backup.export_config(conn))
    backup.restore_config(conn, data)
    assert _crunchyroll_state(conn) == (True, ["managed"], 1)  # the choices made here stand


def test_an_older_backup_made_with_crunchyroll_off_restores_it_switched_off(conn):
    kid = _add_user(conn)
    _crunchyroll_on(conn, kid)
    _crunchyroll_off(conn)
    data = _as_format_7(backup.export_config(conn))
    assert not any(d["kind"] == "crunchyroll" for d in data["domains"])

    # Restored where it is on: the backup's state wins, and it is off.
    _crunchyroll_on(conn)
    backup.restore_config(conn, data)

    # Off, with no rows; who was switched on is remembered for later.
    assert _crunchyroll_state(conn) == (False, ["kid1"], 0)
    assert conn.execute("SELECT COUNT(*) AS c FROM domains WHERE protected = 1").fetchone()["c"] == 0


# ---- the preview: which switches a restore would flip ----

def _youtube(conn, enabled, *curated_ids):
    db.set_setting(conn, "yt_enabled", "1" if enabled else "0")
    conn.execute("UPDATE users SET youtube_stage = NULL")
    for user_id in curated_ids:
        conn.execute("UPDATE users SET youtube_stage = 'curated' WHERE id = ?", (user_id,))
    conn.commit()


def _flips(conn, data):
    """What really changed: restores, and compares the switches before and
    after. {(integration, person's display name or None, now on)}."""
    before = backup._switches_now(conn)
    backup.restore_config(conn, data)
    after = backup._switches_now(conn)
    names = {r["username"]: r["display_name"] for r in conn.execute("SELECT username, display_name FROM users")}
    flips = set()
    for key, (on, people) in after.items():
        if on != before[key][0]:
            flips.add((key, None, on))
        for username in names:
            if (username in people) != (username in before[key][1]):
                flips.add((key, names[username], username in people))
    return flips


def _previewed(conn, data):
    return {(c["integration"], c["person"], c["enabled"]) for c in backup.switch_changes(conn, data)}


def _scenario_all_on(conn):
    a, b = _add_user(conn, "alex"), _add_user(conn, "sam")
    _crunchyroll_on(conn, a)
    _youtube(conn, True, b)


def _scenario_all_off(conn):
    a, b = _add_user(conn, "alex"), _add_user(conn, "sam")
    _crunchyroll_on(conn, a, b)
    _crunchyroll_off(conn)
    _youtube(conn, False, a)


def _scenario_other_people(conn):
    a, c = _add_user(conn, "alex"), _add_user(conn, "jordan")
    _crunchyroll_on(conn, c)
    _youtube(conn, True, a, c)


def _scenario_nobody(conn):
    _add_user(conn, "taylor")
    _crunchyroll_on(conn)
    _youtube(conn, False)


SCENARIOS = {"all_on": _scenario_all_on, "all_off": _scenario_all_off,
             "other_people": _scenario_other_people, "nobody": _scenario_nobody,
             "clean": lambda conn: None}


@pytest.mark.parametrize("old_format", [False, True])
@pytest.mark.parametrize("target", sorted(SCENARIOS))
@pytest.mark.parametrize("source", sorted(SCENARIOS))
def test_the_preview_lists_exactly_the_switches_a_restore_flips(conn, source, target, old_format):
    _clean_install(conn)
    SCENARIOS[source](conn)
    data = backup.export_config(conn)
    if old_format:
        data = _as_format_7(data)
    _clean_install(conn)
    SCENARIOS[target](conn)

    preview = backup.switch_changes(conn, copy.deepcopy(data))
    assert len(preview) == len({(c["integration"], c["person"]) for c in preview})  # each switch once
    assert {(c["integration"], c["person"], c["enabled"]) for c in preview} == _flips(conn, data)
    # Restored: restoring the same file again flips nothing.
    assert backup.switch_changes(conn, copy.deepcopy(data)) == []


def test_the_preview_names_each_change(conn):
    alex, sam = _add_user(conn, "alex"), _add_user(conn, "sam")
    _crunchyroll_on(conn, alex)
    _youtube(conn, True, sam)
    data = backup.export_config(conn)
    _clean_install(conn)
    _add_user(conn, "alex")

    assert backup.switch_changes(conn, data) == [
        {"integration": "youtube", "name": "YouTube", "enabled": True, "person": None},
        {"integration": "youtube", "name": "YouTube", "enabled": True, "person": "Sam"},
        {"integration": "crunchyroll", "name": "Crunchyroll", "enabled": True, "person": None},
        {"integration": "crunchyroll", "name": "Crunchyroll", "enabled": True, "person": "Alex"},
    ]


def test_the_preview_changes_nothing(conn):
    kid = _add_user(conn)
    _crunchyroll_on(conn, kid)
    data = backup.export_config(conn)
    _clean_install(conn)
    conn.commit()
    writes = conn.total_changes
    assert backup.switch_changes(conn, data) != []
    assert conn.total_changes == writes and not conn.in_transaction
    assert _crunchyroll_state(conn) == (False, [], 0)


def test_every_integration_can_be_previewed():
    """A new registry entry has to say how a backup shows who it is on
    for, or the restore preview would miss its switch."""
    import integration_registry
    import integration_switch
    for entry in integration_registry.all_integrations():
        assert integration_switch.manages_rows(entry.key) or entry.key in backup._PERSON_COLUMN, entry.key


def test_an_older_backup_is_told_apart(conn):
    data = backup.export_config(conn)
    assert backup.carries_switches(data)
    assert not backup.carries_switches(_as_format_7(data))
    assert not backup.carries_switches("nonsense")
