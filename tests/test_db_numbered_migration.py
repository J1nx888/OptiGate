"""Numbered migrations (internal #185, common/schema_migrations.py): each runs
once in its own transaction, an up-to-date database starts without the
write lock, and a parent table can be rebuilt without losing its children."""
from __future__ import annotations

import re
import sqlite3

import pytest

import backup
import db
from schema_migrations import CoreVersion, FolderVersion, Migration, MigrationError, MigrationRunner, TableRebuild


def _user_version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _mark(name):
    def apply(conn):
        conn.execute("INSERT INTO settings (key, value) VALUES (?, '1')", (name,))
    return apply


def _settings(conn) -> set[str]:
    return {row["key"] for row in conn.execute("SELECT key FROM settings WHERE key LIKE 'step%'")}


def test_a_fresh_database_is_at_the_latest_number_and_each_folder_at_its_own(conn):
    import integration_folders

    assert _user_version(conn) == len(db.MIGRATIONS)
    for name, module in integration_folders.FOLDERS.modules("migrate"):
        assert FolderVersion(name).read(conn) == len(module.MIGRATIONS)


def test_an_older_database_gets_migration_one_and_its_number(conn):
    conn.execute("ALTER TABLE groups DROP COLUMN bypass_login")
    conn.execute("PRAGMA user_version = 0")

    db.init_db(conn)

    assert "bypass_login" in {row["name"] for row in conn.execute("PRAGMA table_info(groups)")}
    assert _user_version(conn) == len(db.MIGRATIONS)


def test_an_up_to_date_database_starts_without_taking_the_write_lock(conn):
    holder = db.get_conn()
    starting = db.get_conn()
    try:
        holder.execute("BEGIN IMMEDIATE")
        holder.execute("INSERT INTO settings (key, value) VALUES ('held', '1')")
        starting.execute("PRAGMA busy_timeout=0")

        db.init_db(starting)
    finally:
        holder.execute("ROLLBACK")
        holder.close()
        starting.close()


def test_each_migration_commits_on_its_own_and_a_failure_keeps_the_ones_before_it(conn):
    def fails(c):
        _mark("step3")(c)
        raise RuntimeError("step 3 broke")

    runner = MigrationRunner(
        [Migration(1, "one", _mark("step1")), Migration(2, "two", _mark("step2")), Migration(3, "three", fails)],
        FolderVersion("test-folder"),
    )

    with pytest.raises(RuntimeError):
        runner.run(conn)

    assert _settings(conn) == {"step1", "step2"}
    assert FolderVersion("test-folder").read(conn) == 2
    assert not conn.in_transaction


def test_a_migration_runs_only_once(conn):
    runner = MigrationRunner([Migration(1, "one", _mark("step1"))], FolderVersion("test-folder"))

    assert runner.run(conn) == [1]
    assert runner.run(conn) == []
    assert _settings(conn) == {"step1"}


def test_a_migration_another_process_applied_while_this_one_waited_is_skipped(conn):
    migration = Migration(1, "one", _mark("step1"))
    runner = MigrationRunner([migration], FolderVersion("test-folder"))
    other = db.get_conn()
    try:
        FolderVersion("test-folder").write(other, 1)
    finally:
        other.close()

    assert runner._apply(conn, migration) is False
    assert _settings(conn) == set()


@pytest.mark.parametrize("numbers", [(1, 3), (1, 1), (2,), (0, 1)], ids=["gap", "repeat", "not-from-one", "zero"])
def test_migrations_numbered_with_a_gap_or_a_repeat_are_refused(numbers):
    with pytest.raises(ValueError):
        MigrationRunner([Migration(n, f"m{n}", _mark("x")) for n in numbers], CoreVersion())


def _widened_domains_sql() -> str:
    create = re.search(r"CREATE TABLE IF NOT EXISTS domains \(.*?\n\);", db.SCHEMA, re.DOTALL).group(0)
    widened = create.replace("CHECK (kind IN ('generic', 'crunchyroll'))", "CHECK (kind IN ('generic', 'crunchyroll', 'other'))")
    assert widened != create
    return widened


def _dependents(conn, table):
    return sorted(
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger')", (table,))
    )


def test_rebuilding_domains_to_widen_its_kind_keeps_every_grant_path_index_and_trigger(conn):
    now = db.now_iso()
    user = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid','Kid','x',?)",
                        (now,)).lastrowid
    domain = conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'bump', ?)",
                          (r"example\.com", now)).lastrowid
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user, domain))
    conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, '^/watch')", (domain,))
    before = _dependents(conn, "domains")
    children = sorted(row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE '%REFERENCES domains%'"))

    runner = MigrationRunner(
        [Migration(1, "widen domains.kind", TableRebuild("domains", _widened_domains_sql()).apply, rebuilds_parent=True)],
        FolderVersion("test-folder"),
    )
    runner.run(conn)

    assert conn.execute("SELECT COUNT(*) FROM user_domains").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM domain_paths").fetchone()[0] == 1
    assert _dependents(conn, "domains") == before
    assert sorted(row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE '%REFERENCES domains%'")) == children
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.execute("INSERT INTO domains (pattern, mode, kind, created_at) VALUES ('other\\.com', 'splice', 'other', ?)", (now,))
    conn.execute("DELETE FROM domains WHERE id = ?", (domain,))
    assert conn.execute("SELECT COUNT(*) FROM user_domains").fetchone()[0] == 0, "the cascade still works"


def test_a_rebuild_that_leaves_a_broken_reference_is_rolled_back(conn):
    now = db.now_iso()
    user = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid','Kid','x',?)",
                        (now,)).lastrowid
    domain = conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'bump', ?)",
                          (r"example\.com", now)).lastrowid
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user, domain))

    def orphans(c):
        c.execute("DELETE FROM domains")

    runner = MigrationRunner([Migration(1, "orphans", orphans, rebuilds_parent=True)], FolderVersion("test-folder"))

    with pytest.raises(MigrationError):
        runner.run(conn)

    assert conn.execute("SELECT COUNT(*) FROM domains").fetchone()[0] == 1
    assert FolderVersion("test-folder").read(conn) == 0
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_a_reference_broken_before_the_rebuild_does_not_stop_it(conn):
    """An old event of a device that is gone kept a database from being upgraded, and OptiGate from starting."""
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("INSERT INTO network_events (event_type, device_id, source, observed_at) VALUES ('seen', 99, 's', 't')")
    conn.execute("PRAGMA foreign_keys=ON")
    rebuild = TableRebuild("devices", db.table_create_sql("devices"))
    runner = MigrationRunner([Migration(1, "rebuild", rebuild.apply, rebuilds_parent=True)], FolderVersion("test-folder"))

    assert runner.run(conn) == [1]
    assert conn.execute("SELECT device_id FROM network_events").fetchone()[0] == 99


def test_a_table_rebuild_refuses_to_run_with_foreign_keys_on(conn):
    with pytest.raises(MigrationError):
        TableRebuild("domains", _widened_domains_sql()).apply(conn)


def test_a_table_nothing_references_is_rebuilt_with_foreign_keys_on(conn):
    """db._widen_check() rebuilds leaf tables inside the locked migration,
    where foreign keys stay on."""
    conn.execute("INSERT INTO system_events (ts, source, severity, message) VALUES ('t', 's', 'info', 'kept')")
    widened = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'system_events'").fetchone()[0]

    TableRebuild("system_events", widened.replace("detail   TEXT", "detail   TEXT, extra TEXT", 1)).apply(conn)

    assert [row[0] for row in conn.execute("SELECT message FROM system_events")] == ["kept"]
    assert "extra" in [row[1] for row in conn.execute("PRAGMA table_info(system_events)")]
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'idx_system_events_ts'").fetchone()


def test_a_table_rebuild_needs_its_own_tables_create_statement():
    with pytest.raises(ValueError):
        TableRebuild("domains", "CREATE TABLE users (id INTEGER)")


def test_a_restore_keeps_the_databases_number_and_its_backup_carries_none(conn):
    data = backup.export_config(conn)

    backup.restore_config(conn, data)

    assert _user_version(conn) == len(db.MIGRATIONS)
    assert "integration_schema_versions" not in str(data.keys())


def test_a_plain_sqlite_connection_reads_the_number_the_runner_wrote(conn, tmp_path):
    plain = sqlite3.connect(db.DB_PATH)
    try:
        assert plain.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    finally:
        plain.close()
