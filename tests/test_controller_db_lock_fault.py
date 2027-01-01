"""A transient SQLite lock from a concurrent writer must not crash the
controller's health/policy writes -- common/db.py's get_conn() sets
busy_timeout=5000, so a short-lived lock from another connection should
just be a brief wait, not a hard failure that would otherwise take down
ReconcileCycle's health reporting.
"""
from __future__ import annotations

import sqlite3
import threading
import time

import db
from health import report_healthy


def test_report_healthy_waits_out_a_transient_lock_instead_of_failing(conn):
    # `conn` (the fixture) already points db.DB_PATH at a tmp file via
    # monkeypatch. A sqlite3 connection can only be used from the
    # thread that created it (Python's sqlite3 module enforces this by
    # default), so the second connection that holds the competing write
    # lock must be BOTH created and released on the background thread
    # -- not created here and released there.
    #
    # The lock is released on an event, not after a fixed sleep: under
    # load (pytest-xdist in CI) this thread could otherwise wake up after
    # the blocker had already committed, and report_healthy would return
    # instantly with nothing to wait for. The event is set by a timer
    # started only once the clock below is running, so the lock is held
    # for at least `hold_for` of the timed call however the threads get
    # scheduled.
    hold_for = 0.3
    lock_held = threading.Event()
    release = threading.Event()
    blocker_errors: list[BaseException] = []

    def hold_lock_until_released():
        try:
            blocker = db.get_conn()
            try:
                blocker.execute("BEGIN IMMEDIATE")  # takes a real RESERVED write lock
                lock_held.set()
                release.wait(timeout=10)
                blocker.execute("COMMIT")
            finally:
                blocker.close()
        except BaseException as exc:  # noqa: BLE001 -- surfaced by the asserts below
            blocker_errors.append(exc)

    t = threading.Thread(target=hold_lock_until_released)
    t.start()
    timer = threading.Timer(hold_for, release.set)
    try:
        assert lock_held.wait(timeout=5), f"the blocker thread never took the write lock: {blocker_errors!r}"

        # Prove the lock really is held right now: a writer that will not
        # wait (busy_timeout=0) must be refused.
        probe = sqlite3.connect(db.DB_PATH, timeout=0, isolation_level=None)
        try:
            try:
                probe.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                assert "locked" in str(exc)
            else:
                probe.execute("ROLLBACK")
                raise AssertionError("the write lock was not held before the timed call")
        finally:
            probe.close()

        start = time.monotonic()
        timer.start()
        report_healthy(conn, applied_generation=1)  # must block until released, then succeed
        elapsed = time.monotonic() - start
        assert elapsed >= hold_for * 0.9, (
            f"report_healthy returned after {elapsed:.4f}s while the lock was held for at least "
            f"{hold_for}s -- expected it to actually wait for the lock via busy_timeout, "
            "not silently skip or fail instantly"
        )
    finally:
        release.set()
        timer.cancel()
        t.join(timeout=10)

    assert not t.is_alive(), "the blocker thread never finished"
    assert blocker_errors == []
    row = conn.execute("SELECT mode FROM interception_runtime WHERE singleton_id = 1").fetchone()
    assert row["mode"] == "running", "the write must have actually landed once the lock cleared"
