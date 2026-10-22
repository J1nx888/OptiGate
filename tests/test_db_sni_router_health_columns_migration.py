"""common/db.py's _migrate(): adds interception_runtime's
sni_router_mode/sni_router_last_healthy_at/sni_router_fail_reason
columns to a database that predates them -- same idempotent
PRAGMA-table_info-then-ALTER-TABLE pattern _migrate() already used for
nft_mode/nft_last_healthy_at/nft_fail_reason's own prior addition.
These track sni-router's (HAProxy's) own health, written by
controller/sni_router_sync.py on its behalf (see
controller/health.py's report_sni_router_healthy()/
report_sni_router_fail_open()) since HAProxy can't self-report to this
database directly.
"""
from __future__ import annotations

import db


def _drop_sni_router_columns(conn) -> None:
    """Simulates a pre-migration database: recreates interception_runtime
    exactly as it looked before these three columns existed, preserving
    any row already inserted via the normal (post-migration) schema."""
    conn.execute("ALTER TABLE interception_runtime RENAME TO interception_runtime_new")
    conn.execute(
        """
        CREATE TABLE interception_runtime (
            singleton_id        INTEGER PRIMARY KEY CHECK (singleton_id = 1),
            desired_generation   INTEGER NOT NULL DEFAULT 0,
            applied_generation   INTEGER NOT NULL DEFAULT 0,
            mode                 TEXT NOT NULL DEFAULT 'stopped' CHECK (mode IN ('stopped', 'running', 'repair_only', 'fail_open')),
            last_healthy_at      TEXT,
            fail_open_reason     TEXT,
            desired_policy_json  TEXT,
            nft_mode             TEXT NOT NULL DEFAULT 'stopped' CHECK (nft_mode IN ('stopped', 'running', 'fail_open')),
            nft_last_healthy_at  TEXT,
            nft_fail_reason      TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO interception_runtime "
        "(singleton_id, desired_generation, applied_generation, mode, last_healthy_at, "
        "fail_open_reason, desired_policy_json, nft_mode, nft_last_healthy_at, nft_fail_reason) "
        "SELECT singleton_id, desired_generation, applied_generation, mode, last_healthy_at, "
        "fail_open_reason, desired_policy_json, nft_mode, nft_last_healthy_at, nft_fail_reason "
        "FROM interception_runtime_new"
    )
    conn.execute("DROP TABLE interception_runtime_new")
    conn.commit()


def test_fresh_database_already_has_the_sni_router_columns(conn):
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(interception_runtime)")}
    assert {"sni_router_mode", "sni_router_last_healthy_at", "sni_router_fail_reason"} <= columns


def test_migrate_adds_sni_router_columns_to_a_pre_existing_database_without_losing_data(conn):
    conn.execute(
        "INSERT INTO interception_runtime (singleton_id, mode, nft_mode, applied_generation) "
        "VALUES (1, 'running', 'running', 42)"
    )
    conn.commit()
    _drop_sni_router_columns(conn)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(interception_runtime)")}
    assert "sni_router_mode" not in columns

    db._migrate(conn)

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(interception_runtime)")}
    assert {"sni_router_mode", "sni_router_last_healthy_at", "sni_router_fail_reason"} <= columns
    row = conn.execute("SELECT * FROM interception_runtime WHERE singleton_id = 1").fetchone()
    assert row["applied_generation"] == 42, "pre-existing row must survive the migration"
    assert row["mode"] == "running", "unrelated pre-existing columns must survive untouched"
    assert row["sni_router_mode"] == "stopped", "the new column's own schema default"
    assert row["sni_router_last_healthy_at"] is None
    assert row["sni_router_fail_reason"] is None


def test_migrate_is_idempotent_across_repeated_calls(conn):
    _drop_sni_router_columns(conn)

    db._migrate(conn)
    db._migrate(conn)  # a second time, e.g. every container startup -- must not error

    columns = [row["name"] for row in conn.execute("PRAGMA table_info(interception_runtime)")]
    assert columns.count("sni_router_mode") == 1
    assert columns.count("sni_router_last_healthy_at") == 1
    assert columns.count("sni_router_fail_reason") == 1
