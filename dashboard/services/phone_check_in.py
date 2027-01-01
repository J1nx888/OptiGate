"""Check in now: a parent asks a managed phone for a fresh report.

The phone hears it through its held connection (services/phone_wake.py)
and sends its ordinary heartbeat. The phone's next held request names the
last ask it heard, so a phone that can't be reached and one that hears
the box but doesn't report look different on the device page.

The asks live in memory, like the held connections: one is over in
minutes, and a dashboard that restarts only forgets it.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable

from services.phone_wake import PHONE_WAKE
from services.result import Notice, ServiceError

WAITING = "waiting"
ANSWERED = "answered"
NOT_REPORTING = "not_reporting"
UNREACHABLE = "unreachable"

_MS_PER_SECOND = 1000


@dataclass(frozen=True)
class CheckInAsk:
    """One ask and how far it got."""

    # A held connection ends within a minute, so a phone that is online has heard by then.
    PATIENCE_MS = 90 * _MS_PER_SECOND
    # The device page says how the ask went until then.
    KEEP_MS = 5 * 60 * _MS_PER_SECOND

    asked_ms: int
    heard: bool = False
    answered: bool = False

    def state(self, now_ms: int) -> str | None:
        age_ms = now_ms - self.asked_ms
        if age_ms > self.KEEP_MS:
            return None
        if self.answered:
            return ANSWERED
        if age_ms <= self.PATIENCE_MS:
            return WAITING
        return NOT_REPORTING if self.heard else UNREACHABLE


class CheckInAsks:
    """Every phone's last ask, by its managed_devices id."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._asks: dict[int, CheckInAsk] = {}

    def ask(self, managed_id: int) -> None:
        """An ask still waiting is kept, so pressing again changes nothing."""
        with self._lock:
            if self._state(managed_id) != WAITING:
                self._asks[managed_id] = CheckInAsk(self._now_ms())

    def wanted(self, managed_id: int) -> int:
        """When the ask still waiting was made, in milliseconds, or 0: what the held connection compares."""
        with self._lock:
            return self._asks[managed_id].asked_ms if self._state(managed_id) == WAITING else 0

    def heard(self, managed_id: int, seen_ms: int) -> None:
        """The phone's held request says the newest ask it heard."""
        with self._lock:
            ask = self._asks.get(managed_id)
            if ask is not None and ask.asked_ms == seen_ms:
                self._asks[managed_id] = replace(ask, heard=True)

    def answered(self, managed_id: int) -> None:
        """The phone checked in, asked or not: either way its report is fresh."""
        with self._lock:
            ask = self._asks.get(managed_id)
            if ask is not None:
                self._asks[managed_id] = replace(ask, answered=True)

    def forget(self, managed_id: int) -> None:
        with self._lock:
            self._asks.pop(managed_id, None)

    def state(self, managed_id: int) -> str | None:
        with self._lock:
            return self._state(managed_id)

    def _state(self, managed_id: int) -> str | None:
        ask = self._asks.get(managed_id)
        return ask.state(self._now_ms()) if ask else None

    def _now_ms(self) -> int:
        return int(self._clock() * _MS_PER_SECOND)


CHECK_IN_ASKS = CheckInAsks()


class PhoneCheckIn:
    """The device page's Check in now, and how the last one went."""

    def __init__(self, conn: sqlite3.Connection, asks: CheckInAsks = CHECK_IN_ASKS) -> None:
        self._conn = conn
        self._asks = asks

    def ask(self, device_id: int) -> Notice:
        managed_id = self._managed(device_id)
        if managed_id is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        self._asks.ask(managed_id)
        PHONE_WAKE.call(managed_id)

        return Notice("managed.check_in.asked", "Asking the phone to check in now.")

    def state(self, device_id: int) -> str | None:
        managed_id = self._managed(device_id)
        return None if managed_id is None else self._asks.state(managed_id)

    def _managed(self, device_id: int) -> int | None:
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        return row["id"] if row else None
