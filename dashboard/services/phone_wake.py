"""The managed phones' held connections (internal #532, the internal design notes).

Each phone keeps one signed request open to the box (/managed/api/v1/wait).
When a parent wants something from a phone now, such as Locate now, the
box answers that request at once and the phone checks in, instead of at
its next 5-minute check-in. The dashboard serves every request from one
process, so the waiting requests and the admin's request meet here.
"""
from __future__ import annotations

import threading


class PhoneWake:
    """Who is waiting, and the calls that end their wait.

    Every phone has a count that goes up with each call. A waiting request
    remembers the count it started at and ends when the count moves, so a
    call made just before the wait began is still seen. A phone's new
    request is a call too: it ends that phone's older request, which the
    phone has given up on.
    """

    # Each waiting request holds one of the dashboard's threads.
    MAX_WAITING = 8

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._calls: dict[int, int] = {}
        self._waiting = 0

    def start(self, managed_id: int) -> int:
        """A phone's new request; the mark its wait starts from."""
        with self._changed:
            self._bump(managed_id)
            return self._calls[managed_id]

    def call(self, managed_id: int) -> None:
        with self._changed:
            self._bump(managed_id)

    def wait(self, managed_id: int, mark: int, seconds: float) -> None:
        """Until a call after `mark`, at most `seconds`; at once while
        too many requests already wait."""
        with self._changed:
            if self._waiting >= self.MAX_WAITING:
                return

            self._waiting += 1
            try:
                self._changed.wait_for(lambda: self._calls.get(managed_id) != mark, timeout=seconds)
            finally:
                self._waiting -= 1

    def _bump(self, managed_id: int) -> None:
        self._calls[managed_id] = self._calls.get(managed_id, 0) + 1
        self._changed.notify_all()


PHONE_WAKE = PhoneWake()
