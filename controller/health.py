#!/usr/bin/env python3
"""The controller's own health reporting into interception_runtime --
specifically the mode/last_healthy_at/fail_open_reason columns tracking
the controller<->ARP-worker pipeline, deliberately separate from
phase3/nftables-manager's own nft_mode/nft_last_healthy_at/
nft_fail_reason columns so the two subsystems never clobber each
other's status in the shared singleton row.
"""
from __future__ import annotations

import logging
import sqlite3

import db

log = logging.getLogger(__name__)


def _safe_write(conn: sqlite3.Connection, label: str, sql: str, params: tuple) -> None:
    """Runs one health-status INSERT/UPSERT, catching and logging
    (via stdlib `logging`, which never touches the DB) anything it
    raises instead of letting it propagate.

    On a real box with several containers touching the shared SQLite DB
    at once, this write can itself raise `sqlite3.OperationalError:
    database is locked` -- and since these functions are most often
    called FROM an except block already handling some other failure
    (controller/worker_link.py's ReconcileCycle), an uncaught second exception
    here would escape past that try/except and crash the entire caller.
    A failure to WRITE a health status is strictly less severe than
    whatever it was trying to report, or than killing the loop that
    would have retried next cycle -- so every function here goes
    through this helper instead of calling conn.execute()/commit()
    directly."""
    # Every report also stamps its subsystem's *_last_reported_at, healthy
    # or not, which the Health page's staleness check uses (internal #119).
    reported_column = "sni_router_last_reported_at" if label.startswith("report_sni_router") else "last_reported_at"
    try:
        # One commit for the status and its stamp, not two (internal #166).
        with db.transaction(conn):
            conn.execute(sql, params)
            conn.execute(
                f"UPDATE interception_runtime SET {reported_column} = ? WHERE singleton_id = 1", (db.now_iso(),)
            )
    except Exception:  # noqa: BLE001 -- deliberately broad, see docstring above
        log.exception("%s: failed to write health status -- swallowed to avoid killing the caller", label)


def report_healthy(conn: sqlite3.Connection, applied_generation: int) -> None:
    """Call this once per successful reconciliation cycle (see
    controller/worker_link.py's ReconcileCycle)."""
    now = db.now_iso()
    _safe_write(
        conn,
        "report_healthy",
        "INSERT INTO interception_runtime "
        "(singleton_id, applied_generation, mode, last_healthy_at, fail_open_reason) "
        "VALUES (1, ?, 'running', ?, NULL) "
        "ON CONFLICT(singleton_id) DO UPDATE SET "
        "applied_generation = excluded.applied_generation, mode = 'running', "
        "last_healthy_at = excluded.last_healthy_at, fail_open_reason = NULL, still_intercepting = NULL",
        (applied_generation, now),
    )


def report_fail_open(
    conn: sqlite3.Connection, reason: str, applied_generation: int | None = None,
    *, still_intercepting: bool | None = None,
) -> None:
    """Call this when the pipeline is unhealthy.

    still_intercepting says what that means for the devices: True when
    arp-worker keeps the last targets it was given, False when they go
    straight to the router, None when neither is known. The Health page
    words the failure from it.

    applied_generation defaults to None, leaving the column untouched --
    the right choice when the reconciliation cycle itself is what
    failed (a dead worker connection, an exception mid-cycle): there is
    no fresh confirmation of what's actually applied, so the
    last-known-good value stays meaningful and must not be silently
    reset.

    Pass an explicit value when the cycle otherwise succeeded --
    generation_applied really did come back from the worker -- and
    fail_open is being reported for an orthogonal reason (the worker's
    actual packet transmission, not the IPC round-trip, is what's
    failing). Leaving this at None in that case would let a fresh
    INSERT default applied_generation to 0, understating a real, true
    value on the very first fail_open cycle."""
    if applied_generation is None:
        _safe_write(
            conn,
            "report_fail_open",
            "INSERT INTO interception_runtime (singleton_id, mode, fail_open_reason, still_intercepting) "
            "VALUES (1, 'fail_open', ?, ?) "
            "ON CONFLICT(singleton_id) DO UPDATE SET mode = 'fail_open', "
            "fail_open_reason = excluded.fail_open_reason, still_intercepting = excluded.still_intercepting",
            (reason, still_intercepting),
        )
    else:
        _safe_write(
            conn,
            "report_fail_open",
            "INSERT INTO interception_runtime "
            "(singleton_id, applied_generation, mode, fail_open_reason, still_intercepting) "
            "VALUES (1, ?, 'fail_open', ?, ?) "
            "ON CONFLICT(singleton_id) DO UPDATE SET "
            "applied_generation = excluded.applied_generation, mode = 'fail_open', "
            "fail_open_reason = excluded.fail_open_reason, still_intercepting = excluded.still_intercepting",
            (applied_generation, reason, still_intercepting),
        )


def report_sni_router_healthy(conn: sqlite3.Connection) -> None:
    """Call this once per successful controller/sni_router_sync.py sync
    cycle (see that module's own run_loop()) -- specifically the
    sni_router_mode/sni_router_last_healthy_at/sni_router_fail_reason
    columns tracking sni-router's (HAProxy's) own health, deliberately
    separate from this file's other report_* functions so no two
    subsystems ever clobber each other's status in the shared singleton
    row -- same reasoning as nft_mode's own separation from mode above.

    HAProxy itself can't self-report to this database the way
    phase3/nftables-manager's own Go process does for nft_mode --
    sni_router_sync.py's own periodic task reports on its behalf,
    success meaning the admin-socket round-trip (map push) completed
    without error."""
    now = db.now_iso()
    _safe_write(
        conn,
        "report_sni_router_healthy",
        "INSERT INTO interception_runtime "
        "(singleton_id, sni_router_mode, sni_router_last_healthy_at, sni_router_fail_reason) "
        "VALUES (1, 'running', ?, NULL) "
        "ON CONFLICT(singleton_id) DO UPDATE SET "
        "sni_router_mode = 'running', "
        "sni_router_last_healthy_at = excluded.sni_router_last_healthy_at, "
        "sni_router_fail_reason = NULL",
        (now,),
    )


def report_sni_router_fail_open(conn: sqlite3.Connection, reason: str) -> None:
    """Call this when a controller/sni_router_sync.py sync cycle fails
    -- see report_sni_router_healthy()'s own docstring for why this
    reports on HAProxy's behalf rather than HAProxy self-reporting."""
    _safe_write(
        conn,
        "report_sni_router_fail_open",
        "INSERT INTO interception_runtime (singleton_id, sni_router_mode, sni_router_fail_reason) "
        "VALUES (1, 'fail_open', ?) "
        "ON CONFLICT(singleton_id) DO UPDATE SET sni_router_mode = 'fail_open', "
        "sni_router_fail_reason = excluded.sni_router_fail_reason",
        (reason,),
    )


def report_repair_only(conn: sqlite3.Connection, reason: str) -> None:
    """Call this specifically when the worker itself has reported (via
    its own unsolicited "fault" IPC message, reason="lease_expired",
    action="entering_repair_only_mode") that it already sent one
    corrective ARP-restoration round and stopped actively poisoning on
    its own -- a controlled, self-limiting state, genuinely different
    from an outright dead/unreachable worker (report_fail_open, above).
    `interception_runtime.mode`'s 'repair_only' value has its own amber
    dashboard badge, distinct from fail_open's red one (see
    dashboard/dashboard.py's HEALTH_MODE_BADGE_CLASS), so an admin can
    tell "the worker process crashed" apart from "the worker's lease
    merely expired and it already self-corrected."

    Kept as its own function (not a mode= parameter bolted onto
    report_fail_open) so a future third state is just as easy to add
    without threading a growing enum through one function's signature.
    Deliberately leaves applied_generation untouched, same reasoning as
    report_fail_open's own None-generation case: the worker's own
    internal state changed here, not the IPC round-trip that would
    produce a fresh generation to report."""
    _safe_write(
        conn,
        "report_repair_only",
        "INSERT INTO interception_runtime (singleton_id, mode, fail_open_reason) "
        "VALUES (1, 'repair_only', ?) "
        "ON CONFLICT(singleton_id) DO UPDATE SET mode = 'repair_only', "
        "fail_open_reason = excluded.fail_open_reason, still_intercepting = NULL",
        (reason,),
    )
