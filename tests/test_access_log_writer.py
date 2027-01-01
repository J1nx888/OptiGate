"""common/access_log_writer.py and the reply-first helper loop (internal #166):
a log write never delays a verdict, and a log failure never changes one."""
from __future__ import annotations

import queue
import sqlite3
import threading
import time

import pytest

import access_log_writer
import db
import squid_helper
from access_log_writer import AccessLogEntry, AccessLogWriter, Decision, RecentKeys


def _entry(domain="example.com", **overrides) -> AccessLogEntry:
    fields = dict(user_id=None, username="kid", domain=domain, path=None, allowed=True, reason="assigned")
    fields.update(overrides)
    return AccessLogEntry(**fields)


def _rows(sql="SELECT domain FROM access_log ORDER BY id", params=()):
    reader = db.get_conn()
    try:
        return [tuple(r) for r in reader.execute(sql, params)]
    finally:
        reader.close()


def _impatient_conn() -> sqlite3.Connection:
    connection = db.get_conn()
    connection.execute("PRAGMA busy_timeout=50")
    return connection


class _HeldWriteLock:
    """Another process in the middle of a long write."""

    def __enter__(self):
        self._conn = db.get_conn()
        self._conn.execute("BEGIN IMMEDIATE")
        return self

    def __exit__(self, *exc):
        self._conn.execute("ROLLBACK")
        self._conn.close()


class _LinesOnDemand:
    """A stdin the test feeds one line at a time."""

    def __init__(self):
        self._lines: queue.Queue = queue.Queue()

    def send(self, line: str) -> None:
        self._lines.put(line + "\n")

    def close(self) -> None:
        self._lines.put(None)

    def __iter__(self):
        return self

    def __next__(self) -> str:
        line = self._lines.get()
        if line is None:
            raise StopIteration
        return line


class _RepliesWithTimes:
    def __init__(self):
        self.replies: queue.Queue = queue.Queue()

    def write(self, text: str) -> None:
        self.replies.put((text.strip(), _rows("SELECT COUNT(*) FROM access_log")[0][0]))

    def flush(self) -> None:
        pass


# ---- the writer ----

def test_a_submitted_row_is_written_by_the_time_the_writer_closes(conn):
    writer = AccessLogWriter(db.get_conn)
    writer.submit(_entry())
    writer.close()

    assert _rows() == [("example.com",)]


def test_a_row_keeps_the_time_it_was_submitted_not_the_time_it_was_committed(conn, monkeypatch):
    monkeypatch.setattr(db, "now_iso", lambda: "2026-10-08T12:00:00Z")
    writer = AccessLogWriter(db.get_conn)
    writer.submit(_entry())
    monkeypatch.setattr(db, "now_iso", lambda: "2026-10-08T12:00:09Z")
    writer.close()

    assert _rows("SELECT ts FROM access_log") == [("2026-10-08T12:00:00Z",)]


def test_a_repeat_inside_the_dedupe_window_never_reaches_the_queue(conn):
    writer = AccessLogWriter(db.get_conn)
    writer.submit(_entry(path="/page?x=1"))
    writer.submit(_entry(path="/page?x=2"))
    writer.submit(_entry(path="/other"))
    writer.close()

    assert _rows("SELECT path FROM access_log ORDER BY id") == [("/page?x=1",), ("/other",)]


def test_two_processes_logging_the_same_thing_in_one_window_leave_one_row(conn):
    """The in-memory check is per process; the database check inside the
    batch is the guard across helper processes."""
    first, second = AccessLogWriter(db.get_conn), AccessLogWriter(db.get_conn)
    first.submit(_entry())
    first.close()
    second.submit(_entry())
    second.close()

    assert _rows() == [("example.com",)]


def test_duplicates_inside_one_batch_leave_one_row(conn):
    AccessLogWriter._commit(conn, [_entry().stamped(), _entry().stamped()], dropped=0)

    assert _rows() == [("example.com",)]


def test_a_batch_is_one_transaction(conn):
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    AccessLogWriter._commit(conn, [_entry("a.example").stamped(), _entry("b.example").stamped()], dropped=0)
    conn.set_trace_callback(None)

    assert [s for s in statements if s.startswith(("BEGIN", "COMMIT"))] == ["BEGIN IMMEDIATE", "COMMIT"]


def test_a_full_queue_drops_the_oldest_rows_and_counts_them(conn):
    writer = AccessLogWriter(db.get_conn, capacity=2, batch_seconds=0.3)
    for name in ("a", "b", "c", "d", "e"):
        writer.submit(_entry(f"{name}.example"))
    writer.close()

    assert _rows() == [("d.example",), ("e.example",)]
    assert db.get_setting(conn, access_log_writer.DROPPED_ROWS_SETTING) == "3"
    assert db.get_setting(conn, access_log_writer.DROPPED_AT_SETTING)


def test_dropped_counts_from_several_processes_add_up(conn):
    AccessLogWriter._commit(conn, [], dropped=3)
    AccessLogWriter._commit(conn, [], dropped=4)

    assert db.get_setting(conn, access_log_writer.DROPPED_ROWS_SETTING) == "7"


def test_rows_wait_out_a_held_write_lock_and_are_written_afterwards(conn, wait_until):
    writer = AccessLogWriter(_impatient_conn, batch_seconds=0.02)
    with _HeldWriteLock():
        writer.submit(_entry())
        time.sleep(0.3)
        assert _rows() == []

    assert wait_until(lambda: _rows() == [("example.com",)])
    writer.close()
    assert db.get_setting(conn, access_log_writer.DROPPED_ROWS_SETTING) is None


def test_a_batch_that_fails_for_another_reason_is_counted_as_dropped_and_the_writer_lives_on(conn, monkeypatch):
    real = access_log_writer.logging_util.write_access

    def fails_once(connection, **fields):
        if fields["domain"] == "bad.example":
            raise ValueError("unexpected")
        real(connection, **fields)

    monkeypatch.setattr(access_log_writer.logging_util, "write_access", fails_once)
    writer = AccessLogWriter(db.get_conn, batch_seconds=0.02)
    writer.submit(_entry("bad.example"))
    time.sleep(0.2)
    writer.submit(_entry("good.example"))
    writer.close()

    assert _rows() == [("good.example",)]
    assert db.get_setting(conn, access_log_writer.DROPPED_ROWS_SETTING) == "1"


def test_the_writer_refuses_settings_that_could_never_work():
    with pytest.raises(ValueError):
        AccessLogWriter(db.get_conn, capacity=0)


# ---- the in-memory dedupe ----

def test_recent_keys_forgets_a_key_after_the_window():
    now = [0.0]
    recent = RecentKeys(300.0, clock=lambda: now[0])
    assert recent.seen(("k",)) is False
    assert recent.seen(("k",)) is True

    now[0] = 299.0
    assert recent.seen(("k",)) is True

    now[0] = 300.0
    assert recent.seen(("k",)) is False


def test_recent_keys_stays_bounded():
    recent = RecentKeys(300.0, clock=lambda: 0.0)
    for i in range(RecentKeys.MAX_KEYS + 10):
        recent.seen((i,))

    assert len(recent._seen_at) <= RecentKeys.MAX_KEYS


# ---- the helper loop ----

def _start_loop(monkeypatch, handler):
    stdin, stdout = _LinesOnDemand(), _RepliesWithTimes()
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    thread = threading.Thread(target=squid_helper.run, args=("test", 1, handler), daemon=True)
    thread.start()
    return stdin, stdout, thread


def test_squid_is_answered_before_the_row_is_written(conn, monkeypatch):
    stdin, stdout, thread = _start_loop(monkeypatch, lambda c, name: Decision.allow(_entry(name)))
    stdin.send("example.com")
    reply, rows_at_reply = stdout.replies.get(timeout=5)
    stdin.close()
    thread.join(5)

    assert (reply, rows_at_reply) == ("OK", 0)
    assert _rows() == [("example.com",)]


def test_a_held_write_lock_does_not_delay_the_reply(conn, monkeypatch, wait_until):
    stdin, stdout, thread = _start_loop(monkeypatch, lambda c, name: Decision.deny(_entry(name, allowed=False)))
    with _HeldWriteLock():
        started = time.monotonic()
        stdin.send("example.com")
        reply, _ = stdout.replies.get(timeout=2)
        waited = time.monotonic() - started

    assert reply == "ERR"
    assert waited < 1.0, f"the reply took {waited:.2f} s while another process held the write lock"
    assert wait_until(lambda: _rows() == [("example.com",)], timeout=10)
    stdin.close()
    thread.join(10)


def test_a_log_failure_never_changes_a_verdict(conn, monkeypatch):
    def broken_submit(self, entry):
        raise RuntimeError("queue is broken")

    monkeypatch.setattr(AccessLogWriter, "submit", broken_submit)
    stdin, stdout, thread = _start_loop(monkeypatch, lambda c, name: Decision.allow(_entry(name)))
    stdin.send("example.com")
    stdin.send("example.org")
    replies = [stdout.replies.get(timeout=5)[0], stdout.replies.get(timeout=5)[0]]
    stdin.close()
    thread.join(5)

    assert replies == ["OK", "OK"]


def test_a_handler_that_returns_anything_but_a_decision_is_answered_err(conn, monkeypatch):
    stdin, stdout, thread = _start_loop(monkeypatch, lambda c, name: True)
    stdin.send("example.com")
    reply, _ = stdout.replies.get(timeout=5)
    stdin.close()
    thread.join(5)

    assert reply == "ERR"


def _committed_batches(monkeypatch) -> list[int]:
    sizes: list[int] = []
    commit = AccessLogWriter._commit

    def counted(conn, batch, dropped):
        sizes.append(len(batch))
        commit(conn, batch, dropped)

    monkeypatch.setattr(AccessLogWriter, "_commit", staticmethod(counted))
    return sizes


def test_rows_arriving_one_by_one_share_one_batch_instead_of_ending_the_wait(conn, monkeypatch):
    """Each submit() notifies the writer: that must not end the gathering wait."""
    sizes = _committed_batches(monkeypatch)
    writer = AccessLogWriter(db.get_conn, batch_seconds=60.0)

    for index in range(5):
        writer.submit(_entry(domain=f"site{index}.example.com"))
        time.sleep(0.01)

    writer.close()

    assert sizes == [5]


def test_a_full_batch_is_written_without_waiting_out_the_gathering_time(conn, monkeypatch, wait_until):
    sizes = _committed_batches(monkeypatch)
    writer = AccessLogWriter(db.get_conn, batch_seconds=60.0, batch_rows=3)

    for index in range(3):
        writer.submit(_entry(domain=f"site{index}.example.com"))

    wait_until(lambda: sizes == [3])
    writer.close()
