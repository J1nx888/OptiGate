#!/usr/bin/env python3
"""Populates device_bindings from a periodic `ip neigh show` snapshot --
a catch-all discovery source, lower-precedence than
`controller/rtnetlink_listener.py`'s live event listener, for anything
that source misses.

Run via `run_loop()` below, called from `controller/main.py` on its own
background thread and its own DB connection (see `run_loop`'s own
docstring for why a separate connection is required, not just a
separate thread). `device_bindings` freshness -- and therefore Squid's
`common/device_identity.py` identity resolution, and
`controller/policy_state.py`'s nftables policy computation -- depends
on something calling `snapshot_once()` regularly.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import sqlite3
import subprocess

import identity
from periodic import PeriodicTask

log = logging.getLogger("controller.discovery")

# Matches a line like:
#   192.168.1.21 dev enp1s0 lladdr aa:bb:cc:dd:ee:01 REACHABLE
# `ip neigh show`'s output format is stable/documented (iproute2's
# `ip-neighbour(8)`), not guessed.
_NEIGH_LINE_RE = re.compile(
    r"^(?P<ip>\S+)\s+dev\s+(?P<dev>\S+)\s+lladdr\s+(?P<mac>[0-9a-fA-F:]+)\s+(?P<state>\S+)\s*$"
)

# States worth trusting as "this binding is currently real."
# FAILED/INCOMPLETE entries have no lladdr at all (the kernel never
# resolved a MAC for them), so they're already excluded by the regex
# not matching -- this set is the second filter, for entries that DO
# have an lladdr but are in a state that doesn't warrant recording
# (there currently are none excluded this way; kept as an explicit
# allowlist rather than a blocklist so a future, unexpected state
# value fails closed -- gets skipped -- rather than silently trusted).
_TRUSTED_STATES = {"REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT", "NOARP"}

# The subset the kernel has actually verified. The rest (STALE -- including
# entries made from any received ARP request -- and DELAY/PROBE, still being
# checked) are recorded as unconfirmed: they can't move a binding (internal #61).
_CONFIRMED_STATES = {"REACHABLE", "PERMANENT", "NOARP"}


def parse_ip_neigh_output(output: str, lan_iface: str | None = None) -> list[tuple[str, str, str]]:
    """Parses `ip neigh show` output into (ip, mac, state) tuples,
    skipping lines that don't match the expected shape (e.g. FAILED/
    INCOMPLETE entries, which carry no lladdr at all) or whose state
    isn't in _TRUSTED_STATES.

    With `lan_iface`, entries on any other interface are skipped too: a
    neighbour on a Docker bridge (docker0, br-*) is a container, not a
    household device. Recording those made every `docker run`/`docker
    build` step a new unauthenticated "device" whose forwarded traffic
    the containment chain then dropped, whenever `local_network` was
    blank (found live on the smoke-test VM, 2026-09-27).
    """
    results = []
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _NEIGH_LINE_RE.match(line)
        if not m:
            continue
        state = m.group("state").upper()
        if state not in _TRUSTED_STATES:
            continue
        if lan_iface and m.group("dev") != lan_iface:
            continue
        try:
            ipaddress.IPv4Address(m.group("ip"))
        except ValueError:
            continue  # not IPv4 (defense in depth alongside `ip -4`, internal #96)
        results.append((m.group("ip"), m.group("mac").lower(), state))
    return results


def run_ip_neigh_show() -> str:
    """Runs the real `ip neigh show` command. Split out from
    parse_ip_neigh_output() specifically so the parsing logic is unit
    testable against fixed sample output without needing to actually
    run a subprocess or depend on the test machine's real neighbor
    table having any particular content.
    """
    result = subprocess.run(
        # -4: IPv4 only. Without it, IPv6 neighbours were recorded as a
        # device's "ipv4_address" whenever the LAN check was off (internal #96).
        ["ip", "-4", "neigh", "show"], capture_output=True, text=True, timeout=5, check=True
    )
    return result.stdout


# `ip -s neigh show` adds the kernel's cache info to each line, e.g.
#   192.168.1.49 dev enp1s0 lladdr aa:bb:cc:00:00:07  ref 1 used 861/7/856probes 1 REACHABLE
# where "used a/b/c" is seconds since the entry was used / confirmed / updated.
_NEIGH_AGE_RE = re.compile(r"^(?P<ip>\S+)\s+dev\s+\S+\s+lladdr\s+\S+.*?\bused\s+\d+/(?P<confirmed>\d+)/\d+")

# Two addresses whose confirmations are this close together count as equally fresh,
# so the one already bound stays bound.
_SAME_FRESHNESS_SECONDS = 5


def parse_confirmed_ages(output: str) -> dict[str, int]:
    """Parses `ip -s neigh show` output into {ip: seconds since the kernel last confirmed it}."""
    ages: dict[str, int] = {}
    for line in output.splitlines():
        m = _NEIGH_AGE_RE.match(line.strip())
        if m:
            ages[m.group("ip")] = int(m.group("confirmed"))
    return ages


def run_ip_neigh_show_stats() -> str:
    """`ip -4 -s neigh show`: like run_ip_neigh_show() but with each entry's confirmation age."""
    result = subprocess.run(
        ["ip", "-4", "-s", "neigh", "show"], capture_output=True, text=True, timeout=5, check=True
    )
    return result.stdout


def keep_one_confirmed_ip_per_mac(
    entries: list[tuple[str, str, str]], active_ip: dict[str, str], ages: dict[str, int]
) -> list[tuple[str, str, str]]:
    """When one MAC has several confirmed (REACHABLE) addresses in the same snapshot, keeps only the
    one it is actually using. A device that has just changed DHCP address leaves its old address
    REACHABLE for a while; recording both made the binding swing between them on every pass, and
    each swing rewrote the policy sets so the device's real address was missing from them for
    seconds at a time (internal #189).

    The freshest-confirmed address wins; the address already bound wins ties (within
    _SAME_FRESHNESS_SECONDS) so a settled device is never disturbed. Without ages (the stats
    command failed), the bound address wins if it is among them, else the first listed.
    Entries for other MACs, and unconfirmed entries, pass through untouched.
    """
    confirmed: dict[str, list[str]] = {}
    for ip, mac, state in entries:
        if state in _CONFIRMED_STATES:
            confirmed.setdefault(mac, []).append(ip)
    drop: set[tuple[str, str]] = set()
    for mac, ips in confirmed.items():
        if len(ips) < 2:
            continue
        bound = active_ip.get(mac)
        known = [ip for ip in ips if ip in ages]
        if known:
            freshest = min(known, key=lambda ip: ages[ip])
            if bound in known and ages[bound] <= ages[freshest] + _SAME_FRESHNESS_SECONDS:
                keep = bound
            else:
                keep = freshest
        else:
            keep = bound if bound in ips else ips[0]
        drop.update((mac, ip) for ip in ips if ip != keep)
    return [e for e in entries if (e[1], e[0]) not in drop]


def snapshot_once(conn: sqlite3.Connection, lan_iface: str | None = None) -> int:
    """Runs one real `ip neigh show` snapshot and records every
    trusted entry as an observed binding (see
    common/identity.py's record_binding). Returns the number of
    bindings recorded (not necessarily the number of NEW rows --
    record_binding is idempotent for an already-seen (mac, ip) pair).

    A MAC that shows several confirmed addresses is recorded at only one of
    them (see keep_one_confirmed_ip_per_mac).
    """
    entries = parse_ip_neigh_output(run_ip_neigh_show(), lan_iface)
    seen_confirmed: dict[str, int] = {}
    for _ip, mac, state in entries:
        if state in _CONFIRMED_STATES:
            seen_confirmed[mac] = seen_confirmed.get(mac, 0) + 1
    if any(n > 1 for n in seen_confirmed.values()):
        try:
            ages = parse_confirmed_ages(run_ip_neigh_show_stats())
        except (OSError, subprocess.SubprocessError):
            ages = {}
        active_ip = {
            r["mac_address"]: r["ipv4_address"]
            for r in conn.execute("SELECT mac_address, ipv4_address FROM device_bindings WHERE active = 1")
        }
        entries = keep_one_confirmed_ip_per_mac(entries, active_ip, ages)
    for ip, mac, state in entries:
        identity.record_binding(conn, mac, ip, source="snapshot", confirmed=state in _CONFIRMED_STATES)
    return len(entries)


def run_loop(interval: float, on_error=None, on_success=None, lan_iface: str | None = None) -> PeriodicTask:
    """Starts `snapshot_once()` running on a fixed interval, on its own
    background thread, until the returned `PeriodicTask.stop()` is
    called. Mirrors `controller/lease.py`'s `HeartbeatPacer` usage in
    `controller/main.py` -- same "start it, hold onto the handle, stop()
    it in the shutdown path" shape.

    Deliberately does NOT accept a `conn` parameter -- it opens its OWN
    connection internally, lazily, the first time the background thread
    actually runs. `sqlite3.Connection` objects are only usable from the
    thread that *created* them (`check_same_thread=True`, `db.get_conn()`'s
    own default), so handing this loop a connection built on the
    caller's thread (e.g. main.py's own `health_conn`) fails the same
    way a shared connection would; only a connection built ON this
    loop's own background thread works, which means this function has
    to be the one to build it. Callers just need `db.DB_PATH` already
    set correctly before this starts, the same way every other
    component in this codebase (dashboard, the Squid helpers) relies on
    `db.DB_PATH` already being right rather than being told the path
    directly.

    A failed snapshot (the `ip` command missing, a transient subprocess
    error, a malformed line) is reported via `on_error` rather than
    killing the loop -- matching every other periodic task in this
    codebase (`HeartbeatPacer`, `main.py`'s own reconcile-cycle handling)
    in treating one bad cycle as a reason to log and retry next
    interval, not a reason to stop discovering devices entirely.
    """
    state: dict[str, sqlite3.Connection] = {}

    def task() -> None:
        conn = state.get("conn")
        if conn is None:
            import db  # local import: mirrors _build_db_backed_provider's own lazy `import db`

            conn = db.get_conn()
            db.init_db_once(conn)
            state["conn"] = conn
        snapshot_once(conn, lan_iface)

    pt = PeriodicTask(interval, task, on_error=on_error, on_success=on_success, thread_name="discovery-snapshot")
    pt.start()
    return pt
