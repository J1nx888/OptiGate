#!/usr/bin/env python3
"""A Squid helper's verdict, and the writer that logs it afterwards.

A helper used to write its access_log row before answering Squid, so
another process holding the write lock delayed a real connection by up
to busy_timeout (internal #166). Now a handler returns a `Decision`: the
verdict plus the rows to log. common/squid_helper.py answers Squid
first, then hands the rows to an `AccessLogWriter`, which commits them
in batches on its own thread.

Two guarantees: a log failure never changes a verdict (internal #64), and a
log write never delays one.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from typing import Callable

import db
import logging_util

log = logging.getLogger("access_log_writer")

# Every helper process adds its dropped rows to this settings counter.
DROPPED_ROWS_SETTING = "access_log_dropped_rows"
# When rows were last dropped, for the Health page.
DROPPED_AT_SETTING = "access_log_dropped_at"


@dataclass(frozen=True)
class AccessLogEntry:
    """Model: one access_log row to write. Fields as logging_util.log_access()."""

    user_id: int | None
    username: str
    domain: str
    path: str | None
    allowed: bool
    reason: str
    series_id: str | None = None
    series_name: str | None = None
    device_id: int | None = None
    ip_address: str | None = None
    block_source: str | None = None
    ts: str | None = None

    def stamped(self) -> AccessLogEntry:
        """This entry with its time fixed, so a batch delay never moves it."""
        if self.ts is not None:
            return self

        return AccessLogEntry(**{**asdict(self), "ts": db.now_iso()})

    def dedupe_key(self) -> tuple:
        """What logging_util's dedupe compares: the path without its query string."""
        path = self.path.split("?", 1)[0] if self.path is not None else None
        return (self.username, self.domain, self.allowed, self.series_id, path)


@dataclass(frozen=True)
class Decision:
    """Model: a helper's verdict and the rows that record it."""

    allowed: bool
    entries: tuple[AccessLogEntry, ...] = ()

    @classmethod
    def allow(cls, *entries: AccessLogEntry) -> Decision:
        return cls(True, entries)

    @classmethod
    def deny(cls, *entries: AccessLogEntry) -> Decision:
        return cls(False, entries)


class RecentKeys:
    """Cache: the dedupe keys this process logged within the dedupe
    window, so a repeat is skipped without asking the database. The
    database check stays the guard across processes."""

    MAX_KEYS = 5000

    def __init__(self, window_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._window = window_seconds
        self._clock = clock
        self._seen_at: dict[tuple, float] = {}

    def seen(self, key: tuple) -> bool:
        """True for a repeat inside the window; otherwise remembers the key."""
        now = self._clock()
        seen_at = self._seen_at.get(key)
        if seen_at is not None and now - seen_at < self._window:
            return True

        if len(self._seen_at) >= self.MAX_KEYS:
            self._forget_expired(now)

        self._seen_at[key] = now
        return False

    def _forget_expired(self, now: float) -> None:
        self._seen_at = {key: at for key, at in self._seen_at.items() if now - at < self._window}
        if len(self._seen_at) >= self.MAX_KEYS:
            self._seen_at.clear()


class AccessLogWriter:
    """Writer: queues access_log rows and commits them in batches on its
    own thread, so a held write lock never delays a Squid reply. When the
    queue is full the oldest row is dropped and counted."""

    def __init__(
        self,
        connect: Callable[[], sqlite3.Connection],
        *,
        batch_seconds: float = 0.25,
        batch_rows: int = 200,
        capacity: int = 10_000,
    ) -> None:
        if batch_seconds <= 0 or batch_rows <= 0 or capacity <= 0:
            raise ValueError("batch_seconds, batch_rows and capacity must be positive")

        self._connect = connect
        self._batch_seconds = batch_seconds
        self._batch_rows = batch_rows
        self._capacity = capacity
        self._queue: deque[AccessLogEntry] = deque()
        self._recent = RecentKeys(logging_util.DEDUPE_WINDOW_SECONDS)
        self._dropped = 0
        self._changed = threading.Condition()
        self._closing = False
        self._thread = threading.Thread(target=self._run, name="access-log-writer", daemon=True)
        self._thread.start()

    def submit(self, entry: AccessLogEntry) -> None:
        """Never blocks on the database; drops the oldest queued row when full."""
        if self._recent.seen(entry.dedupe_key()):
            return

        with self._changed:
            if len(self._queue) >= self._capacity:
                self._queue.popleft()
                self._dropped += 1

            self._queue.append(entry.stamped())
            self._changed.notify()

    def close(self, timeout: float = 10.0) -> None:
        """Flushes whatever is queued, then stops the thread."""
        with self._changed:
            self._closing = True
            self._changed.notify()

        self._thread.join(timeout)

    def _run(self) -> None:
        conn: sqlite3.Connection | None = None
        while True:
            batch, dropped, closing = self._next_batch()
            if batch or dropped:
                try:
                    conn = conn or self._connect()
                    self._commit(conn, batch, dropped)
                except sqlite3.OperationalError as exc:
                    # Locked past busy_timeout: keep the rows for the next round.
                    log.warning("access_log batch of %d row(s) delayed: %s", len(batch), exc)
                    self._put_back(batch, dropped)
                    if closing:
                        return

                    time.sleep(self._batch_seconds)
                    continue
                except Exception:  # noqa: BLE001 -- the writer must outlive one bad batch
                    log.exception("access_log batch of %d row(s) dropped", len(batch))
                    self._put_back([], dropped + len(batch))

            if closing and not batch:
                return

    def _next_batch(self) -> tuple[list[AccessLogEntry], int, bool]:
        """Waits for rows, lets a batch gather, and takes up to batch_rows."""
        with self._changed:
            while not self._queue and not self._dropped and not self._closing:
                self._changed.wait()

            self._gather()

            batch = [self._queue.popleft() for _ in range(min(len(self._queue), self._batch_rows))]
            dropped, self._dropped = self._dropped, 0
            return batch, dropped, self._closing

    def _gather(self) -> None:
        """Waits out batch_seconds, or until a full batch or close: each new
        row's notify wakes this wait without ending it."""
        deadline = time.monotonic() + self._batch_seconds
        while not self._closing and len(self._queue) < self._batch_rows:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return

            self._changed.wait(remaining)

    def _put_back(self, batch: list[AccessLogEntry], dropped: int) -> None:
        with self._changed:
            self._queue.extendleft(reversed(batch))
            while len(self._queue) > self._capacity:
                self._queue.popleft()
                dropped += 1

            self._dropped += dropped

    @staticmethod
    def _commit(conn: sqlite3.Connection, batch: list[AccessLogEntry], dropped: int) -> None:
        """One transaction: the rows (each through the dedupe check) and
        this process's dropped-row count."""
        with db.transaction(conn):
            for entry in batch:
                logging_util.write_access(conn, **asdict(entry))

            if dropped:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + excluded.value",
                    (DROPPED_ROWS_SETTING, str(dropped)),
                )
                db.set_setting(conn, DROPPED_AT_SETTING, db.now_iso())
