"""common/db.py's _delete_retired_dns_settings(): the settings rows left
from before the move from AdGuard are deleted once, and a restore can't
bring them back."""
from __future__ import annotations

import backup
import db

RETIRED = {
    "adguard_url": "http://127.0.0.1:3000",
    "adguard_username": "optigate-api",
    "adguard_password": "s3cret",
    "optigate_rewrite_managed": "optigate.home 192.168.1.200",
    "adguard_report_sync_watermark": "2026-10-01T00:00:00Z",
    "adguard_import_report": "[]",
    "adguard_imported_at": "2026-10-01T00:00:00Z",
    "adguard_import_dismissed_at": "2026-10-02T00:00:00Z",
    "dns_server": "technitium",
    "dns_server_applied": "technitium",
    "dns_server_changed": '{"to": "technitium"}',
}


def _an_upgraded_database(conn) -> None:
    """The database as the Technitium release leaves it: the rows, no marker."""
    conn.execute("DELETE FROM settings WHERE key = ?", (db.RETIRED_DNS_SETTINGS_MIGRATION_MARKER,))
    for key, value in RETIRED.items():
        db.set_setting(conn, key, value)


def _retired(conn) -> dict:
    return {key: db.get_setting(conn, key) for key in RETIRED}


def test_the_retired_rows_are_deleted_and_nothing_else(conn):
    _an_upgraded_database(conn)
    db.set_setting(conn, "admin_username", "parent")
    db.set_setting(conn, "dns_server_alert", '{"problem": "unreachable"}')  # the live alert stays

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    assert _retired(conn) == dict.fromkeys(RETIRED)
    assert db.get_setting(conn, "admin_username") == "parent"
    assert db.get_setting(conn, "dns_server_alert") == '{"problem": "unreachable"}'
    assert db.get_setting(conn, db.RETIRED_DNS_SETTINGS_MIGRATION_MARKER) is not None


def test_the_deletion_runs_once(conn):
    _an_upgraded_database(conn)
    db.init_db(conn)
    db.set_setting(conn, "adguard_url", "http://127.0.0.1:3000")

    db.init_db(conn)  # the marker is set: nothing is deleted again

    assert db.get_setting(conn, "adguard_url") == "http://127.0.0.1:3000"


def test_a_restored_older_backup_does_not_bring_them_back(conn):
    data = backup.export_config(conn)
    data["settings"].update(RETIRED)  # an older release's backup carried these

    backup.restore_config(conn, data, {"adguard_username": "optigate-api", "adguard_password": "s3cret"})

    assert _retired(conn) == dict.fromkeys(RETIRED)
