"""common/db.py's get_conn(): the per-connection settings (internal #166)."""
from __future__ import annotations

import db


def _pragma(connection, name):
    return connection.execute(f"PRAGMA {name}").fetchone()[0]


def test_a_default_connection_does_not_sync_every_commit(conn):
    assert _pragma(conn, "synchronous") == 1, "NORMAL"


def test_a_durable_connection_syncs_every_commit(conn):
    durable = db.get_conn(durable=True)
    try:
        assert _pragma(durable, "synchronous") == 2, "FULL"
    finally:
        durable.close()


def test_every_connection_limits_the_wal_file_and_keeps_the_existing_settings(conn):
    assert _pragma(conn, "journal_size_limit") == db.JOURNAL_SIZE_LIMIT_BYTES
    assert _pragma(conn, "journal_mode") == "wal"
    assert _pragma(conn, "busy_timeout") == 5000
    assert _pragma(conn, "foreign_keys") == 1


def test_the_admin_api_and_the_classic_pages_use_durable_connections(conn):
    import dashboard as dashboard_module
    from webapi import context

    classic = dashboard_module.get_db()
    try:
        assert _pragma(classic, "synchronous") == 2
    finally:
        classic.close()

    with dashboard_module.app.app_context():
        assert _pragma(context.conn(), "synchronous") == 2


def test_set_setting_does_not_write_a_value_that_is_already_stored(conn):
    db.set_setting(conn, "sni_router_stat_squid_backend", "7")
    before = conn.total_changes

    db.set_setting(conn, "sni_router_stat_squid_backend", "7")
    assert conn.total_changes == before

    db.set_setting(conn, "sni_router_stat_squid_backend", "8")
    assert conn.total_changes == before + 1
    assert db.get_setting(conn, "sni_router_stat_squid_backend") == "8"
