#!/usr/bin/env python3
"""Active, rate-limited ARP scanning -- "only when stale or onboarding
a new device."

Distinct from every other controller/*discovery*.py module in this
codebase: those all passively observe something else's traffic
(discovery.py reads the kernel's own `ip neigh show` state, and
dashboard/dns_report_sync.py refreshes bindings from DNS lookups). This module is the
only one that deliberately *provokes* fresh traffic -- nudging the
kernel's own neighbor-resolution state machine for a specific,
already-known-but-stale IP -- rather than just reading in a signal
that already exists on its own.

This module deliberately doesn't send raw ARP itself -- only
phase3/arp-worker does. The controller container runs with every
capability dropped except CHOWN and DAC_OVERRIDE, so it couldn't (internal #83). It
doesn't need to:
opening a plain UDP socket and sendto()-ing a closed port on the target
IP is enough to force the kernel's routing layer to (re)resolve that
destination's link-layer address as a side effect, even though the
"connection" itself always fails (a real ICMP port-unreachable,
delivered asynchronously, never surfaces as a Python exception on this
send). This works for both shapes this module needs: a completely
absent neighbor entry (transitions to INCOMPLETE -- the kernel
attempting a fresh resolution) and an already-stale one (kicks off
re-verification) -- no new op on phase3/arp-worker's IPC protocol
needed, keeping the controller/worker privilege split unchanged.

This module ONLY ever nudges -- it never itself writes
device_bindings. Any resulting resolution (the device is genuinely
still on the LAN) is picked up by controller/discovery.py's own
already-running `ip neigh show` snapshot loop on its next tick,
recorded with source='snapshot' exactly like any other passively
observed entry -- deliberately not duplicated here. This mirrors
discovery.py's own narrow-scope precedent (one module, one
job, never re-implementing another module's write path); see that
module's docstring for the same reasoning applied to a different
source.

"Onboarding a new device" is newcomers.py's: there is no binding here to
refresh for a device not seen yet. This module's whole job is refreshing
bindings that already exist but have gone quiet.
"""
from __future__ import annotations

import logging
import socket
import sqlite3

import db
from periodic import PeriodicTask

log = logging.getLogger("controller.active_scan")

# Any closed UDP port works -- nothing is expected to be listening
# there, and the port number itself carries no meaning beyond being
# unprivileged (>1024) and vanishingly unlikely to have a real service
# bound to it on a home LAN device.
_NUDGE_PORT = 39999


def nudge(ipv4_address: str) -> None:
    """Sends one UDP datagram to a closed port on `ipv4_address` -- see
    this module's docstring for why this alone is enough to trigger
    real ARP resolution without CAP_NET_RAW. Fire-and-forget: the
    datagram is never expected to reach a real listener, and any
    OSError raised synchronously (e.g. no route to that address at
    all) is swallowed here -- a failed nudge just leaves that IP
    however it already was, the same outcome as never having nudged
    it, not a reason to fail the whole scan cycle over one bad address.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(b"", (ipv4_address, _NUDGE_PORT))
    except OSError as exc:
        log.debug("nudge to %s failed synchronously (ignored): %s", ipv4_address, exc)
    finally:
        sock.close()


class StaleScan:
    """Nudges the active bindings not seen for `stale_after_seconds`, at
    most `limit` per pass, and remembers which: the ones nudged longest ago
    go first. By age alone, `limit` devices that are switched off would
    take every pass and no other stale address would ever be checked."""

    def __init__(self, stale_after_seconds: float, limit: int) -> None:
        self._stale_after_seconds = stale_after_seconds
        self._limit = limit
        self._passes = 0
        self._nudged_in: dict[str, int] = {}

    def run(self, conn: sqlite3.Connection) -> int:
        """One pass. Returns how many were nudged (0 when every binding is
        fresh)."""
        stale = self._stale(conn)
        self._nudged_in = {ip: nudged for ip, nudged in self._nudged_in.items() if ip in stale}
        self._passes += 1

        targets = sorted(stale, key=lambda ip: self._nudged_in.get(ip, 0))[:self._limit]
        for ip in targets:
            nudge(ip)
            self._nudged_in[ip] = self._passes

        return len(targets)

    def _stale(self, conn: sqlite3.Connection) -> list[str]:
        """Oldest first."""
        rows = conn.execute(
            "SELECT ipv4_address FROM device_bindings "
            "WHERE active = 1 AND last_seen_at < ? ORDER BY last_seen_at ASC",
            (db.iso_secs_ago(self._stale_after_seconds),),
        ).fetchall()
        return [row["ipv4_address"] for row in rows]


def run_loop(
    interval: float,
    stale_after_seconds: float,
    limit: int,
    on_error=None,
    on_success=None,
) -> PeriodicTask:
    """Starts `StaleScan` running on a fixed interval, on its own
    background thread, until the returned `PeriodicTask.stop()` is
    called -- same shape as every other controller/*discovery*.py
    run_loop in this codebase, including opening its own DB connection
    lazily on the background thread (see discovery.run_loop's own
    docstring for why that's required, not just a style choice:
    sqlite3.Connection objects are only usable from the thread that
    created them).

    A failed scan cycle (a DB error) is reported via `on_error` rather
    than killing the loop -- this source is purely a freshness nudge,
    never load-bearing for correctness, so a missed cycle just means
    a stale binding stays stale a bit longer until the next cycle
    succeeds.
    """
    return PeriodicTask.with_connection(
        interval, StaleScan(stale_after_seconds, limit).run, thread_name="active-scan",
        on_error=on_error, on_success=on_success,
    )
