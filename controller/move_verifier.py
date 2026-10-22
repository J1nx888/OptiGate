"""Decides held device moves: genuine DHCP change or MAC spoofing (internal #39).

When an Ignore/Bypass device's MAC is confirmed at a new IP while it
still holds another, common/identity.py holds the move in
`binding_move_checks` instead of applying it, since a copy of that MAC
on a second machine would otherwise inherit the device's unfiltered
access. This loop resolves each held move:

1. Wait SETTLE_SECONDS from detection. The kernel keeps a neighbour
   REACHABLE for up to ~45 s after its last confirmation (1.5 x
   base_reachable_time), so the old address can look alive for a while
   after a genuine move.
2. Nudge the old IP (active_scan.nudge: a UDP datagram that makes the
   kernel ARP for it), then wait ANSWER_SECONDS.
3. If the old binding was confirmed after the nudge, both addresses
   answer with the same MAC at once: spoofing. The new IP goes into
   `spoof_quarantine` (intercepted, all traffic dropped, see
   policy_state/desired_state) and an error event is recorded. Otherwise
   it was a real move and the binding moves as usual.

Accepted gap: a copy of the MAC used while the real device is offline
can't be told apart from the real device (docs/security/overview.md).
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable

import active_scan
import db
import identity
import system_events
from periodic import PeriodicTask

log = logging.getLogger("controller.move_verifier")

SETTLE_SECONDS = 60.0
ANSWER_SECONDS = 10.0


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_once(
    conn: sqlite3.Connection, now: datetime | None = None, nudge: Callable[[str], None] = active_scan.nudge
) -> int:
    """Advances every held move one step. Returns how many were resolved."""
    now = now or datetime.now(timezone.utc)
    resolved = 0
    for check in conn.execute("SELECT * FROM binding_move_checks").fetchall():
        if check["nudged_at"] is None:
            if now - _parse(check["detected_at"]) >= timedelta(seconds=SETTLE_SECONDS):
                nudge(check["old_ipv4"])
                conn.execute(
                    "UPDATE binding_move_checks SET nudged_at = ? WHERE mac_address = ?",
                    (_iso(now), check["mac_address"]),
                )
            continue
        if now - _parse(check["nudged_at"]) < timedelta(seconds=ANSWER_SECONDS):
            continue

        old = conn.execute(
            "SELECT active, last_confirmed_at FROM device_bindings WHERE mac_address = ? AND ipv4_address = ?",
            (check["mac_address"], check["old_ipv4"]),
        ).fetchone()
        still_live = (
            old is not None and old["active"] and old["last_confirmed_at"] is not None
            and _parse(old["last_confirmed_at"]) > _parse(check["nudged_at"])
        )
        conn.execute("DELETE FROM binding_move_checks WHERE mac_address = ?", (check["mac_address"],))
        if still_live:
            _quarantine(conn, check, now)
        else:
            log.info("held move for %s confirmed genuine: %s -> %s",
                     check["mac_address"], check["old_ipv4"], check["new_ipv4"])
            identity.record_binding(
                conn, check["mac_address"], check["new_ipv4"], source="active_scan", allow_held_move=True
            )
        resolved += 1
    return resolved


def _quarantine(conn: sqlite3.Connection, check: sqlite3.Row, now: datetime) -> None:
    stamp = _iso(now)
    conn.execute(
        "INSERT INTO spoof_quarantine (ipv4_address, mac_address, device_id, detected_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(ipv4_address) DO UPDATE SET "
        "mac_address = excluded.mac_address, device_id = excluded.device_id, last_seen_at = excluded.last_seen_at",
        (check["new_ipv4"], check["mac_address"], check["device_id"], stamp, stamp),
    )
    label_row = conn.execute("SELECT label FROM devices WHERE id = ?", (check["device_id"],)).fetchone()
    name = f'"{label_row["label"]}" ' if label_row is not None and label_row["label"] else ""
    log.warning("possible MAC spoofing: %s at %s while live at %s", check["mac_address"], check["new_ipv4"],
                check["old_ipv4"])
    system_events.log_event(
        conn, "mac_spoof", "error",
        f"Possible MAC spoofing: device {name}({check['mac_address']}) is still answering at "
        f"{check['old_ipv4']}, and another machine is using the same MAC at {check['new_ipv4']}. "
        f"{check['new_ipv4']} is quarantined until you clear it on the Devices page.",
    )


def run_loop(interval: float, on_error=None, on_success=None) -> PeriodicTask:
    """Runs check_once() on its own thread with its own DB connection,
    same shape as active_scan.run_loop()."""
    state: dict[str, sqlite3.Connection] = {}

    def task() -> None:
        conn = state.get("conn")
        if conn is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            state["conn"] = conn
        check_once(conn)

    pt = PeriodicTask(interval, task, on_error=on_error, on_success=on_success, thread_name="move-verifier")
    pt.start()
    return pt
