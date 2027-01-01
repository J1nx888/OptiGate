#!/usr/bin/env python3
"""Generic "call this on a fixed interval, in the background, until
stopped" primitive.

Factored out of controller/lease.py's HeartbeatPacer when
controller/discovery.py's discovery loop needed the exact same
thread-lifecycle/error-handling shape: a background thread that must
stop promptly, and that reports -- rather than dies from -- a failing
callback. HeartbeatPacer is now a thin, same-interface subclass of
this; see its own docstring.

In common/ since internal #463, so the dashboard's background loops use it
too instead of each writing the same loop out again.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from typing import Callable, Generic, TypeVar

import db

log = logging.getLogger(__name__)

T = TypeVar("T")
S = TypeVar("S")


class ThreadConnection:
    """The DB connection of one background loop, opened on its first use,
    which is on the loop's own thread: a sqlite3 connection only works on
    the thread that opened it (check_same_thread), so a loop can't be
    handed one from the caller's thread."""

    def __init__(self) -> None:
        self._conn: sqlite3.Connection | None = None

    def get(self) -> sqlite3.Connection:
        if self._conn is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            self._conn = conn
        return self._conn

    def close(self) -> None:
        """Closes the connection if one was opened; the next get() opens a
        new one. Only on the loop's own thread, like get()."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None


class CarriedState(Generic[S]):
    """A step that hands its result to the next cycle:
    `state = check(conn, state)`, starting from None. A check that raises
    leaves the state as it was."""

    def __init__(self, check: Callable[[sqlite3.Connection, S | None], S]) -> None:
        self._check = check
        self._state: S | None = None

    def __call__(self, conn: sqlite3.Connection) -> None:
        self._state = self._check(conn, self._state)


class _BuiltOnce(Generic[T]):
    """`build(conn)` on the first cycle, then `step()` on what it built
    every cycle. A build that raises is tried again next cycle, on the
    same connection."""

    def __init__(self, build: Callable[[sqlite3.Connection], T], step: Callable[[T], None]) -> None:
        self._connection = ThreadConnection()
        self._build = build
        self._step = step
        self._built: list[T] = []

    def __call__(self) -> None:
        if not self._built:
            self._built.append(self._build(self._connection.get()))
        self._step(self._built[0])


class PeriodicTask:
    """Calls `task()` on a background thread every `interval` seconds,
    until `stop()` is called.

    `task` is expected to raise on failure -- this class does not retry
    beyond "try again next interval," and does not reconnect/repair
    anything on the caller's behalf. A raised exception is reported via
    `on_error` (if given) rather than propagating, so one bad cycle never
    kills the background thread.

    `on_success` fires after every cycle that does NOT raise --
    including the ordinary case where nothing was ever failing to begin
    with. It's the caller's job (see
    `system_events.failure_recovery_callbacks()`) to decide whether a
    given success is notable; this class makes no judgment about that,
    it just reports every non-raising cycle the same way it reports
    every raising one via `on_error`.

    `_tick()` below wraps both `on_error` and `on_success` in their own
    try/except, logging via the stdlib `logging` module (which never
    touches the DB, so it can't fail the same way) rather than letting
    either one bring the loop down: every real caller's `on_error` (see
    `system_events.failure_recovery_callbacks()`) writes a row to the
    shared SQLite DB, and on a box with several containers touching
    that DB at once, `conn.execute()` can itself raise
    `sqlite3.OperationalError: database is locked` -- an unguarded
    second exception there would kill this task's entire background
    thread outright, the one failure mode this class exists to prevent,
    just one level removed.

    `on_stop` fires exactly once, on this same background thread, right
    before it exits -- whether the final cycle returned cleanly or
    raised. It exists for a `task` that owns a resource only its own
    thread may touch (a `sqlite3.Connection` is thread-affine by
    default, e.g. `controller/rtnetlink_listener.py`'s) and needs a
    guaranteed place to release it on shutdown, regardless of which
    cycle happened to be running when `stop()` was called.
    """

    def __init__(
        self,
        interval: float,
        task: Callable[[], None],
        on_error: Callable[[Exception], None] | None = None,
        on_success: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
        *,
        thread_name: str = "periodic-task",
        stop_event: threading.Event | None = None,
        first_cycle_always: bool = False,
    ) -> None:
        self._interval = interval
        self._task = task
        self._on_error = on_error
        self._on_success = on_success
        self._on_stop = on_stop
        self._thread_name = thread_name
        # A caller's own event stops the task as stop() does (the
        # dashboard's tests stop a loop that way).
        self._stop = stop_event if stop_event is not None else threading.Event()
        # True runs the first cycle even when the stop came first: a
        # dashboard loop promises a round at start, and its tests set
        # the stop before starting it to get exactly that one round.
        self._first_cycle_always = first_cycle_always
        self._thread: threading.Thread | None = None

    @classmethod
    def with_connection(
        cls,
        interval: float,
        sync: Callable[[sqlite3.Connection], None],
        *,
        thread_name: str,
        on_error: Callable[[Exception], None] | None = None,
        on_success: Callable[[], None] | None = None,
        stop_event: threading.Event | None = None,
        first_cycle_always: bool = False,
    ) -> PeriodicTask:
        """Starts a task calling `sync(conn)` with a DB connection of its
        own, opened on the first cycle on its own thread and closed when
        it stops."""
        connection = ThreadConnection()
        pt = cls(interval, lambda: sync(connection.get()), on_error=on_error, on_success=on_success,
                 on_stop=connection.close, thread_name=thread_name, stop_event=stop_event,
                 first_cycle_always=first_cycle_always)
        pt.start()
        return pt

    @classmethod
    def in_background(
        cls,
        interval: float,
        step: Callable[[sqlite3.Connection], None],
        *,
        thread_name: str,
        failure: str,
        stop_event: threading.Event | None = None,
    ) -> threading.Thread:
        """with_connection() for a loop whose only failure handling is the
        log: a cycle that raises is logged as `failure` (with the
        traceback) and the next cycle runs as usual. The first cycle
        runs even if `stop_event` is already set. Returns the running
        thread."""
        def _log_failure(_exc: Exception) -> None:
            log.exception("%s: %s", thread_name, failure)

        return cls.with_connection(interval, step, thread_name=thread_name, on_error=_log_failure,
                                   stop_event=stop_event, first_cycle_always=True).thread

    @classmethod
    def with_built(
        cls,
        interval: float,
        build: Callable[[sqlite3.Connection], T],
        step: Callable[[T], None],
        *,
        thread_name: str,
        on_error: Callable[[Exception], None] | None = None,
        on_success: Callable[[], None] | None = None,
    ) -> PeriodicTask:
        """Like with_connection(), for a loop that keeps objects across
        cycles: `build(conn)` makes them on the first cycle (and again
        after a build that raised), and every cycle calls `step(built)`."""
        pt = cls(interval, _BuiltOnce(build, step), on_error=on_error, on_success=on_success,
                 thread_name=thread_name)
        pt.start()
        return pt

    @property
    def thread(self) -> threading.Thread:
        """The background thread, once start() has run."""
        if self._thread is None:
            raise RuntimeError(f"{self._thread_name} was never started")
        return self._thread

    @property
    def stop_requested(self) -> bool:
        """True once stop() has been called. Lets a `task` that polls in
        its own inner loop (rather than returning quickly every cycle --
        e.g. controller/rtnetlink_listener.py's blocking netlink read)
        cooperate with shutdown instead of running until it happens to
        return on its own."""
        return self._stop.is_set()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name=self._thread_name)
        self._thread.start()

    def stop(self) -> None:
        """Signals the task to stop and waits for the background thread
        to actually exit. Safe to call even if start() was never
        called."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self._interval * 5 + 1)

    def _run(self) -> None:
        # Runs once immediately, THEN waits `interval` between every
        # later call -- a naive `while not self._stop.wait(interval):
        # task()` would delay every caller's very first cycle by a full
        # `interval`, which is fatal for a long-interval caller like
        # common/category_fetch.py's 86400s (24h) default: category
        # subscriptions would never populate until the process had been
        # running continuously for a full day. The `_stop.is_set()`
        # guard covers stop() racing in before this thread's first tick
        # (start() returns immediately; nothing otherwise stops a
        # stop-before-first-tick sequence from still running one cycle
        # it shouldn't).
        try:
            if self._first_cycle_always or not self._stop.is_set():
                self._tick()
            while not self._stop.wait(self._interval):
                self._tick()
        finally:
            # Runs exactly once, on this same background thread, no
            # matter how the loop above ended -- including when the very
            # last tick raised and stop() was requested during the
            # post-error backoff wait rather than between clean cycles.
            # Exists so a task that owns a thread-affine resource (e.g.
            # rtnetlink_listener.py's sqlite3 connection, which can only
            # be closed from the thread that created it) has a reliable
            # place to release it, instead of every such task
            # reimplementing its own try/finally around the whole loop.
            if self._on_stop is not None:
                self._safe_report(self._on_stop)

    def _tick(self) -> None:
        try:
            self._task()
        except Exception as exc:  # noqa: BLE001 -- deliberately broad: any
            # failure here must not kill the loop silently: it gets
            # reported via on_error and the loop keeps ticking so a
            # transient failure doesn't permanently stop the task.
            if self._on_error is not None:
                self._safe_report(self._on_error, exc)
        else:
            if self._on_success is not None:
                self._safe_report(self._on_success)

    def _safe_report(self, callback: Callable[..., None], *args: object) -> None:
        """Calls `callback` (on_error or on_success), swallowing and
        logging anything IT raises instead of letting that escape --
        see this class's own docstring for the real incident this
        guards against. `callback` failing to report a result is
        strictly less severe than it killing the whole periodic task
        over it."""
        try:
            callback(*args)
        except Exception:  # noqa: BLE001 -- deliberately broad, see above
            log.exception(
                "%s: on_error/on_success callback itself raised -- swallowed to keep the task alive",
                self._thread_name,
            )


class RunNowRequest:
    """A dashboard "run now" button for a controller loop: the dashboard,
    a separate process, writes a fresh timestamp to `setting`, and the
    loop notices it on its next cycle. Each new value counts once, so one
    click runs once, and a second click (a new value) runs again.

    The value already stored counts as seen. stored() reads it on the
    caller's thread before the loop thread starts, so a request written
    while the first cycle runs is still new, and a restart doesn't take
    an old click for a new one."""

    def __init__(self, setting: str, seen: str) -> None:
        self._setting = setting
        self._seen = seen

    @classmethod
    def seen_at_start(cls, setting: str) -> RunNowRequest:
        return cls(setting, cls.stored(setting))

    @staticmethod
    def stored(setting: str) -> str:
        """The setting's value now, read on a connection of its own."""
        conn = db.get_conn()
        try:
            db.init_db_once(conn)
            return db.get_setting(conn, setting, "") or ""
        finally:
            conn.close()

    def consume(self, conn: sqlite3.Connection) -> bool:
        """True once for each new request."""
        requested = db.get_setting(conn, self._setting, "") or ""
        if not requested or requested == self._seen:
            return False

        self._seen = requested
        return True


class Throttle:
    """Policy: lets a step inside a faster loop run at most once every
    `interval` seconds. The first check is always due."""

    def __init__(self, interval: float, clock: Callable[[], float] = time.monotonic) -> None:
        if interval <= 0:
            raise ValueError(f"interval must be positive, got {interval!r}")

        self._interval = interval
        self._clock = clock
        self._last_run: float | None = None

    def due(self) -> bool:
        """True when the step should run now; that counts as its run."""
        now = self._clock()
        if self._last_run is not None and now - self._last_run < self._interval:
            return False

        self._last_run = now
        return True
