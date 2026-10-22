"""common/db.py's _migrate(): concurrent-startup regression coverage.

Every container (proxy/dashboard/controller) plus every periodic task's
own lazily-opened connection calls db.init_db() once at its own
startup, independently, against the SAME shared SQLite file. Before
_migrate() wrapped its PRAGMA-table_info-then-ALTER-TABLE checks in a
single BEGIN IMMEDIATE transaction, two callers racing that check
against a genuinely pre-migration database could both read "column not
present" before either had actually run its own ALTER, and the loser
crashed with sqlite3.OperationalError: duplicate column name --
confirmed live 2026-09-20 on the smoke-test VM (optigate-proxy lost
this exact race on categories.last_subscription_hash against another
container that had added it a few milliseconds earlier).
"""
from __future__ import annotations

import sqlite3
import threading
import time

import db


def _drop_last_subscription_hash_column(conn) -> None:
    """Recreates categories exactly as it looked before the column
    existed -- see test_db_category_subscription_hash_migration.py's
    own copy of this helper for the full explanation of why foreign
    keys/legacy_alter_table need toggling off around the rename."""
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        conn.execute("ALTER TABLE categories RENAME TO categories_new")
        conn.execute(
            """
            CREATE TABLE categories (
                id               INTEGER PRIMARY KEY,
                name             TEXT UNIQUE NOT NULL,
                subscription_url TEXT,
                last_synced_at   TEXT,
                is_global        INTEGER NOT NULL DEFAULT 0,
                created_at       TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO categories (id, name, subscription_url, last_synced_at, is_global, created_at) "
            "SELECT id, name, subscription_url, last_synced_at, is_global, created_at FROM categories_new"
        )
        conn.execute("DROP TABLE categories_new")
        conn.commit()
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def test_migrate_begin_immediate_blocks_a_concurrent_caller(conn):
    """The actual mechanism the fix relies on: one connection's BEGIN
    IMMEDIATE must make a second connection's own BEGIN IMMEDIATE block
    (not race past it), since that's what turns two independent
    check-then-ALTER sequences into one serialized sequence. sqlite3's
    own busy_timeout (db.get_conn() sets 5000ms) is what makes the
    second connection wait rather than fail outright."""
    conn.execute("BEGIN IMMEDIATE")
    result: dict[str, object] = {}
    finished = threading.Event()

    def attempt_second_begin() -> None:
        # sqlite3 connections are thread-affine (check_same_thread
        # defaults to True) -- created here, inside the thread that
        # actually uses it, matching how every real caller in this
        # codebase opens its own lazy per-thread connection anyway.
        second = db.get_conn()
        try:
            second.execute("BEGIN IMMEDIATE")
            result["acquired"] = True
            second.execute("COMMIT")
        except BaseException as exc:  # pragma: no cover - failure path only
            result["error"] = exc
        finally:
            second.close()
        finished.set()

    t = threading.Thread(target=attempt_second_begin)
    t.start()
    try:
        still_blocked = not finished.wait(timeout=0.3)
        assert still_blocked, (
            "a second BEGIN IMMEDIATE must block while the first is still "
            "open, not race past it"
        )
    finally:
        conn.execute("COMMIT")
        t.join(timeout=5)

    assert result.get("acquired") is True, (
        f"second connection should acquire the lock once the first commits: {result}"
    )


class _PausingConnection(sqlite3.Connection):
    """A connection that pauses mid-statement the first time it runs the
    PRAGMA table_info(categories) check, so a test can deterministically
    force a second connection to attempt db.init_db() while this one is
    still inside its own migration transaction -- reconstructing the
    exact interleaving that used to crash, instead of relying on OS
    thread-scheduling luck to maybe hit the race.

    A fixed short sleep, not an event B sets: B's own db.init_db() call
    contests the SAME write lock from its very first statement
    (executescript(SCHEMA)'s CREATE TABLE IF NOT EXISTS calls are still
    real write statements even when every table already exists), so B
    can never reach a point of its own to signal "go ahead" -- it's
    correctly blocked, by design, for as long as this pause lasts.
    Waiting on such a signal here would just race this sleep against
    B's own busy_timeout with no ordering guarantee at all."""

    _pause: threading.Event

    def execute(self, sql, *args, **kwargs):  # type: ignore[override]
        result = super().execute(sql, *args, **kwargs)
        if isinstance(sql, str) and sql.strip().upper() == "PRAGMA TABLE_INFO(CATEGORIES)":
            self._pause.set()
            time.sleep(1.0)
        return result


def test_two_connections_racing_the_same_missing_column_never_crash(conn):
    """Forces the exact interleaving that used to crash: connection A's
    check for categories.last_subscription_hash pauses mid-transaction
    (after acquiring BEGIN IMMEDIATE's write lock but before it
    commits), while connection B attempts the identical db.init_db()
    call concurrently. Without the fix, B would run its own
    check-then-ALTER as an independent autocommit sequence and could
    read "absent" before A's ALTER had committed. With the fix, B's own
    BEGIN IMMEDIATE simply blocks until A commits, so B's check
    correctly sees the column already present and skips its own ALTER
    -- and neither connection ever raises."""
    _drop_last_subscription_hash_column(conn)

    pause = threading.Event()
    errors: list[BaseException] = []

    def run_a() -> None:
        # Created here, inside the thread that uses it -- sqlite3
        # connections are thread-affine (check_same_thread defaults to
        # True).
        conn_a = sqlite3.connect(db.DB_PATH, timeout=5.0, isolation_level=None, factory=_PausingConnection)
        conn_a._pause = pause
        conn_a.execute("PRAGMA journal_mode=WAL")
        conn_a.execute("PRAGMA busy_timeout=5000")
        conn_a.execute("PRAGMA foreign_keys=ON")
        conn_a.row_factory = sqlite3.Row
        try:
            db.init_db(conn_a)
        except BaseException as exc:
            errors.append(exc)
        finally:
            conn_a.close()

    def run_b() -> None:
        # Waits for A to be mid-transaction (holding the write lock)
        # before even trying, so this exercises the "B contends for a
        # lock A already holds" path deterministically rather than
        # depending on which thread the OS happens to schedule first.
        pause.wait(timeout=5)
        conn_b = db.get_conn()  # busy_timeout=5000, comfortably longer than A's 1s pause
        try:
            db.init_db(conn_b)
        except BaseException as exc:
            errors.append(exc)
        finally:
            conn_b.close()

    t_a = threading.Thread(target=run_a)
    t_b = threading.Thread(target=run_b)
    t_a.start()
    t_b.start()
    t_a.join(timeout=10)
    t_b.join(timeout=10)

    assert not errors, f"concurrent db.init_db() calls must never raise: {errors}"

    columns = [row["name"] for row in conn.execute("PRAGMA table_info(categories)")]
    assert columns.count("last_subscription_hash") == 1
