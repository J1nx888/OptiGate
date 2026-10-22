#!/usr/bin/env python3
"""Detects a per-target ARP-poisoning stall by watching
`Worker.SentCounters()` (phase3/arp-worker/internal/worker/worker.go),
relayed to this process every heartbeat as `HeartbeatAck.sent_counters`
(see controller/main.py's `arp_send_health`). That counter is
incremented unconditionally, once per target per poison tick, by
arp-worker's own send loop -- it never depends on the target device's
own activity (idle vs. actively browsing) or reachability, only on
whether arp-worker itself attempted the send. So a target's counter
going quiet while it's still in the desired-poisoning set is a real
signal that arp-worker's own loop stopped touching that target -- not a
proxy for "the device went idle," which this metric cannot see and
would never explain a stall (see this module's own module-level note in
common/db.py's `arp_stall_incidents` table comment for the full
reasoning, including the flip side: a counter that keeps climbing
normally during some OTHER reported outage does not rule this bug out,
it only means the fault, if any, is downstream of arp-worker's own send
loop).

Exists to answer a concrete ask: individual devices have repeatedly
lost interception for ~5-7 minutes and self-recovered with nothing
anywhere logging it (see OptiGate#25). The data needed to catch this
was already being transmitted on the wire every 2 seconds and simply
discarded -- this module is the first thing that actually reads it.

Same sibling shape as active_scan.py/discovery.py: a `run_loop()`
opening its own lazily-created, thread-affine DB connection on its own
background thread (sqlite3.Connection objects are only usable from the
thread that created them) via a PeriodicTask.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Callable

import db
import system_events
from ipc_client import Target
from periodic import PeriodicTask, Throttle
from reconcile import DesiredState

log = logging.getLogger("controller.arp_stall_detector")

_ENABLED_SETTING_KEY = "arp_stall_detector_enabled"

# How much older than the check interval a sent_counters snapshot may be
# before a cycle is skipped outright, rather than risk misattributing a
# heartbeat-pipeline outage (already covered by ARP_SEND_FAILURE_THRESHOLD
# in controller/main.py) to a per-target stall. 3x is generous slack for
# ordinary scheduling jitter while still catching a snapshot that's
# genuinely gone stale (the heartbeat pacer itself has stopped updating it).
_SNAPSHOT_STALE_MULTIPLE = 3


def check_once(
    conn: sqlite3.Connection,
    desired_state_factory: Callable[[sqlite3.Connection], DesiredState],
    get_snapshot: Callable[[], dict],
    threshold_seconds: float,
    check_interval: float,
    state: dict[str, dict],
    now: float,
) -> None:
    """One detection cycle: compare each currently-desired target's
    sent_counters value against what `state` last saw for it, opening/
    closing `arp_stall_incidents` rows on a transition. Pure enough to
    unit-test directly against a fake `now`/snapshot -- the only I/O is
    reading `desired_state_factory(conn)`/`get_snapshot()` (both
    injected) and writing to `conn`.

    `desired_state_factory` takes `conn` explicitly rather than being a
    ready-made zero-arg closure -- a `sqlite3.Connection` is only usable
    from the thread that created it, and run_loop()'s `conn` belongs to
    THIS module's own background thread, never controller/main.py's
    main-thread `desired_state_provider` closure (whose connection
    belongs there). Passing `conn` explicitly here is what makes that
    the only connection this function's desired-state read can
    possibly use.

    `state` is the caller's own long-lived dict (one entry per target
    IP: `{"count", "last_change", "stalled"}`), mutated in place across
    calls -- this is what lets stall/recovery be detected as a
    transition without needing a DB round-trip just to ask "was this
    target already stalled."
    """
    if db.get_setting(conn, _ENABLED_SETTING_KEY, "1") != "1":
        return

    snapshot = get_snapshot()
    snapshot_at = snapshot.get("sent_counters_at")
    if snapshot_at is None or now - snapshot_at > check_interval * _SNAPSHOT_STALE_MULTIPLE:
        # No heartbeat data yet, or the heartbeat pacer itself has
        # stopped updating it -- that's a heartbeat-pipeline problem
        # (already surfaced via ARP_SEND_FAILURE_THRESHOLD/health.py),
        # not a per-target stall. Evaluating a frozen snapshot here
        # would misattribute it.
        return
    sent_counters: dict[str, int] = snapshot.get("sent_counters") or {}

    desired = desired_state_factory(conn)
    desired_by_ip: dict[str, Target] = {t.ip: t for t in desired.targets}

    for ip, target in desired_by_ip.items():
        count = sent_counters.get(ip, 0)
        entry = state.get(ip)
        if entry is None:
            state[ip] = {"count": count, "last_change": now, "stalled": False}
            continue

        if count != entry["count"]:
            was_stalled = entry["stalled"]
            entry["count"] = count
            entry["last_change"] = now
            entry["stalled"] = False
            if was_stalled:
                _close_incident(conn, ip, resumed_sent_count=count, note=None)
            continue

        if not entry["stalled"] and now - entry["last_change"] >= threshold_seconds:
            entry["stalled"] = True
            _open_incident(conn, target, stalled_sent_count=count)

    # Targets no longer in the desired set: if one was mid-stall, close
    # it as a set-removal (not a confirmed recovery -- the counter never
    # actually resumed, the target just stopped being relevant), per
    # arp_stall_incidents' own `note` column doc.
    for ip in [ip for ip in state if ip not in desired_by_ip]:
        entry = state.pop(ip)
        if entry["stalled"]:
            _close_incident(
                conn, ip, resumed_sent_count=None,
                note="target left the desired-poisoning set while still stalled "
                "(reclassified/removed) -- not a confirmed recovery",
            )


def _open_incident(conn: sqlite3.Connection, target: Target, stalled_sent_count: int) -> None:
    device_row = conn.execute(
        "SELECT d.id AS device_id, d.label FROM device_bindings b "
        "LEFT JOIN devices d ON d.id = b.device_id "
        "WHERE b.mac_address = ? AND b.active = 1 LIMIT 1",
        (target.mac,),
    ).fetchone()
    device_id = device_row["device_id"] if device_row else None
    device_label = device_row["label"] if device_row else None
    label_for_message = device_label or target.ip

    conn.execute(
        "INSERT INTO arp_stall_incidents "
        "(target_ip, target_mac, device_id, device_label, started_at, stalled_sent_count) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (target.ip, target.mac, device_id, device_label, db.now_iso(), stalled_sent_count),
    )
    system_events.log_event(
        conn, "arp_stall", "error",
        f"ARP send counter for {label_for_message} ({target.ip}) stalled at "
        f"{stalled_sent_count} -- confirmed sighting of an arp-worker-send-loop-level "
        "cause. A non-stalled counter during some OTHER reported outage does not rule "
        "this bug out -- it only means that stall, if any, happened downstream of "
        "arp-worker's own send loop.",
    )
    log.warning("ARP send counter stalled for %s (%s)", label_for_message, target.ip)


def _close_incident(
    conn: sqlite3.Connection, ip: str, resumed_sent_count: int | None, note: str | None
) -> None:
    conn.execute(
        "UPDATE arp_stall_incidents SET ended_at = ?, resumed_sent_count = ?, note = ? "
        "WHERE target_ip = ? AND ended_at IS NULL",
        (db.now_iso(), resumed_sent_count, note, ip),
    )
    if resumed_sent_count is not None:
        system_events.log_event(conn, "arp_stall", "recovery", f"ARP send counter for {ip} resumed")
        log.info("ARP send counter recovered for %s", ip)
    else:
        log.info("ARP stall incident for %s closed: %s", ip, note)


def close_left_open(conn: sqlite3.Connection) -> int:
    """Closes every incident still open from before this detector started.

    "Is this target stalled" lives only in check_once's in-memory `state`,
    so an incident open when the controller stopped could never be closed
    by a later recovery: it stayed "ongoing" forever. Called once, before
    the first check. A target that is in fact still stalled opens a fresh
    incident after `threshold_seconds`, exactly as any new stall would.
    Returns how many were closed."""
    closed = conn.execute(
        "UPDATE arp_stall_incidents SET ended_at = ?, note = ? WHERE ended_at IS NULL",
        (db.now_iso(), db.ARP_STALL_RESTART_NOTE),
    ).rowcount
    if closed:
        log.info("closed %d ARP stall incident(s) left open by a controller restart", closed)
    return closed


# Every check took the write lock to delete nothing (internal #166).
PRUNE_INTERVAL_SECONDS = 3600.0


def prune(conn: sqlite3.Connection, retention_days: float) -> None:
    """Deletes closed incidents older than `retention_days` -- see
    arp_stall_incidents' own schema comment for why a time cutoff (not
    system_events' row-count cap) is the right fit: this table is
    already one row per discrete event, never per-tick, so volume stays
    negligible regardless."""
    conn.execute(
        "DELETE FROM arp_stall_incidents WHERE ended_at IS NOT NULL AND ended_at < ?",
        (db.iso_secs_ago(retention_days * 86400),),
    )


def run_loop(
    interval: float,
    threshold_seconds: float,
    desired_state_factory: Callable[[sqlite3.Connection], DesiredState],
    get_snapshot: Callable[[], dict],
    retention_days: float = 30.0,
    on_error=None,
    on_success=None,
) -> PeriodicTask:
    """Starts `check_once()` running on a fixed interval, on its own
    background thread, until the returned `PeriodicTask.stop()` is
    called -- same shape as active_scan.run_loop.

    `desired_state_factory` is called with THIS loop's own lazily-
    created connection on every cycle (see check_once's own docstring
    for why it must never be a ready-made closure bound to a different
    thread's connection).

    A failed cycle (a DB error) is reported via `on_error` rather than
    killing the loop, matching every other periodic task here -- a
    missed cycle just delays detecting/closing an incident by one more
    `interval`, it's never load-bearing for interception itself.
    """
    conn_holder: dict[str, sqlite3.Connection] = {}
    state: dict[str, dict] = {}
    started: list[bool] = []
    prune_due = Throttle(PRUNE_INTERVAL_SECONDS)

    def task() -> None:
        import time as _time

        conn = conn_holder.get("conn")
        if conn is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            conn_holder["conn"] = conn
        if not started:
            # Before the first check, while `state` is still empty: retried
            # next cycle if it fails, like any other DB error here.
            close_left_open(conn)
            conn.commit()
            started.append(True)
        check_once(conn, desired_state_factory, get_snapshot, threshold_seconds, interval, state, _time.time())
        if prune_due.due():
            prune(conn, retention_days)

        conn.commit()

    pt = PeriodicTask(interval, task, on_error=on_error, on_success=on_success, thread_name="arp-stall-detector")
    pt.start()
    return pt
