#!/usr/bin/env python3
"""Looks up addresses arp-worker heard asking for the router that it has
no target for (internal #823).

A device new to the network, or one with a new hardware address, sends
its traffic straight to the router. Nothing of it passes through the box,
so until this it was found, and filtered, only by the next network sweep,
up to an hour later. Its question for the router is a broadcast, which
the box does hear.

A request can be forged, so it is only a reason to look: the address is
nudged (active_scan.nudge()), and the kernel's own ARP exchange with it is
what records a device, as for every other source. How many are looked up
is limited for the same reason. One left out is found by the sweep.
"""
from __future__ import annotations

import dataclasses
import sqlite3
import threading
import time
from typing import Callable, Iterable

import active_scan
import matching
from ipc_client import Target
from periodic import PeriodicTask

INTERVAL_SECONDS = 2.0
# The kernel first asks an old holder of the address it still remembers,
# for about 8 s, and only asks everyone at the next nudge after that.
RETRY_SECONDS = 10.0
MAX_NUDGES = 3
MAX_WAITING = 64
MAX_NUDGES_PER_CYCLE = 16


@dataclasses.dataclass
class _Lookup:
    nudges: int = 0
    next_at: float = 0.0


class Newcomers:
    """The addresses waiting to be looked up. The heartbeat thread reports
    them and this loop's own thread checks them."""

    def __init__(
        self, nudge: Callable[[str], None] = active_scan.nudge, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._nudge = nudge
        self._clock = clock
        self._lock = threading.Lock()
        self._waiting: dict[Target, _Lookup] = {}

    def report(self, requesters: Iterable[Target]) -> None:
        with self._lock:
            for requester in requesters:
                if len(self._waiting) >= MAX_WAITING:
                    return
                self._waiting.setdefault(requester, _Lookup())

    def check(self, conn: sqlite3.Connection) -> int:
        """Nudges what is due. Returns how many."""
        now = self._clock()
        nudged = 0

        for requester, lookup in self._due(now):
            if lookup.nudges >= MAX_NUDGES or not self._is_new(conn, requester):
                self._forget(requester)
            elif nudged < MAX_NUDGES_PER_CYCLE:
                self._nudge(requester.ip)
                lookup.nudges += 1
                lookup.next_at = now + RETRY_SECONDS
                nudged += 1

        return nudged

    def run_loop(self, on_error=None, on_success=None) -> PeriodicTask:
        return PeriodicTask.with_connection(
            INTERVAL_SECONDS, self.check, thread_name="newcomers", on_error=on_error, on_success=on_success,
        )

    def _due(self, now: float) -> list[tuple[Target, _Lookup]]:
        with self._lock:
            return [(requester, lookup) for requester, lookup in self._waiting.items() if lookup.next_at <= now]

    def _forget(self, requester: Target) -> None:
        with self._lock:
            self._waiting.pop(requester, None)

    @staticmethod
    def _is_new(conn: sqlite3.Connection, requester: Target) -> bool:
        """On the home network and not where the box already has it. An
        ignored device is no target either, and asks for the router all day."""
        if not matching.ip_in_configured_lan(conn, requester.ip):
            return False

        return conn.execute(
            "SELECT 1 FROM device_bindings WHERE active = 1 AND ipv4_address = ? AND mac_address = ?",
            (requester.ip, requester.mac),
        ).fetchone() is None
