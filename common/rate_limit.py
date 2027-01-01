#!/usr/bin/env python3
"""A small, in-memory, per-key sliding-window rate limiter for login-style
brute-force protection.

Shared by the admin app's sign-in (dashboard/webapi/sign_in_limits.py),
the captive portal's kid login (dashboard/captive_portal_server.py), the
Kids Dashboard's site check (dashboard/kids_page.py) and phone enrolment
(dashboard/managed_api.py), so all reuse one mechanism instead of
separate hand-rolled copies.

Stdlib-only (`threading` + `time`) -- this module is flat-copied into
every image that copies `common/*.py` (see each Dockerfile's own `COPY`
line), including the `proxy` container, which must never need `pip` (see
`common/auth.py`'s own docstring on the same constraint). Nothing in
`proxy/` currently imports this module, but it must stay stdlib-only
regardless, on the same footing as everything else in `common/`.

In-memory, per-process, deliberately not a new DB table: losing lockout
state across a process restart is an accepted tradeoff for a LAN-only
deployment. Each login surface should hold its OWN module-level `RateLimiter` instance
rather than sharing one between logically different surfaces -- state
has to live somewhere that outlives any single request/connection, and a
flood against one surface should never exhaust a different surface's own
budget.
"""
from __future__ import annotations

import threading
import time


class RateLimiter:
    """Tracks failed attempts per key (e.g. a source IP) in a sliding
    window. A password check counts its attempt before it runs, with
    `try_acquire()`, and gives it back with `release()` if the password was
    right: checking first and counting afterwards let guesses sent at the
    same moment all through (internal #823). Thread-safe: Flask's waitress runs multiple worker threads,
    and `captive_portal_server.py`'s `ThreadingHTTPServer` hands each
    connection its own thread -- both can call the same instance's
    methods concurrently.

    Holds only keys with a failure still inside the window: a check of an
    unknown key stores nothing, and once more than `PRUNE_ABOVE` keys are
    held, the next failure drops every key whose failures have all expired
    (internal #463: each blank captive-portal login used to leave a key behind).
    """

    PRUNE_ABOVE = 1024

    def __init__(self, max_attempts: int, window_seconds: float):
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def is_limited(self, key: str) -> bool:
        """True if `key` has already recorded `max_attempts` failures
        within the current window."""
        now = time.monotonic()
        with self._lock:
            recent = self._recent(key, now)
            if recent:
                self._attempts[key] = recent
            else:
                self._attempts.pop(key, None)
            return len(recent) >= self._max_attempts

    def try_acquire(self, key: str) -> int:
        """Counts an attempt if `key` has one left, in one step. How many it
        now has in the window, or 0 when it is refused."""
        now = time.monotonic()
        with self._lock:
            if len(self._recent(key, now)) >= self._max_attempts:
                return 0
            return self._add(key, now)

    def release(self, key: str) -> None:
        """Gives back one attempt, the newest."""
        with self._lock:
            attempts = self._attempts.get(key, [])
            if len(attempts) > 1:
                attempts.pop()
            else:
                self._attempts.pop(key, None)

    def record_failure(self, key: str) -> int:
        """Counts an attempt even over the limit. How many `key` now has in the window."""
        with self._lock:
            return self._add(key, time.monotonic())

    def key_count(self) -> int:
        with self._lock:
            return len(self._attempts)

    def clear(self, key: str) -> None:
        """Call on a successful attempt so a legitimate user who
        mistyped a password a few times isn't left one mistake away
        from a lockout on their next, correct, attempt."""
        with self._lock:
            self._attempts.pop(key, None)

    def _add(self, key: str, now: float) -> int:
        if len(self._attempts) > self.PRUNE_ABOVE:
            self._attempts = {
                held: recent for held in self._attempts if (recent := self._recent(held, now))
            }

        attempts = [*self._recent(key, now), now]
        self._attempts[key] = attempts
        return len(attempts)

    def _recent(self, key: str, now: float) -> list[float]:
        return [t for t in self._attempts.get(key, []) if now - t < self._window_seconds]
