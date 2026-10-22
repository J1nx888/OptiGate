"""Watches the host's kernel/NIC tuning (nic-tuning/, conntrack-tuning/).

The box's stability depends on a handful of settings that are applied at boot
by systemd units and sysctl drop-ins: the two conntrack sysctls above all
(without them, downloads start and then slowly choke as legitimate packets are
marked `invalid`), plus the NIC's RPS mask, offloads, interrupt coalescing and
EEE. On 2026-09-25 a power-cycle left two of them un-applied for hours with
nothing noticing (the internal development log, "2026-09-25 night").

The host diagnostic poller (diagnostic-poller/) re-reads them every 10 seconds
and writes `tuning` next to its heartbeat, one line per setting:

    <epoch seconds> <ISO time>
    <name> <expected> <actual> ok|BAD

docker-compose.yml bind-mounts that directory read-only at /diagnostics. This
module turns the file into a Health-page status and records ONE system_events
row when a setting drifts (and one when everything is right again), the same
one-event-per-transition shape as diagnostic_poller_status.py."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import db
import system_events

log = logging.getLogger("host_tuning_status")

TUNING_PATH = Path(os.environ.get("OG_DIAGNOSTICS_DIR", "/diagnostics")) / "tuning"
# Six missed 10-second updates; past this the poller (or its tuning check) is not running.
STALE_AFTER_SECONDS = 60
DEFAULT_INTERVAL_SECONDS = 60.0
EVENT_SOURCE = "host_tuning"

# Settings whose drift is called out as urgent, with what it causes.
CRITICAL = {
    "net.netfilter.nf_conntrack_tcp_be_liberal": "downloads start, then slowly stall (packets wrongly marked invalid)",
    "net.netfilter.nf_conntrack_checksum": "packets wrongly marked invalid, so downloads stall",
}


def status(path: Path | None = None, now: float | None = None) -> dict:
    """{"state": "ok" | "drift" | "stale" | "not_installed", "checks": [...], "bad": [...],
    "age_seconds", "checked_at"}. Each check is {"name", "expected", "actual", "ok", "critical", "effect"}.
    "not_installed": no report file (an older poller, or not a Linux host). An unreadable or garbled
    file counts as stale."""
    now = time.time() if now is None else now
    path = TUNING_PATH if path is None else path
    empty = {"checks": [], "bad": [], "age_seconds": None, "checked_at": None}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {"state": "not_installed", **empty}
    except OSError:
        return {"state": "stale", **empty}
    try:
        header = lines[0].split()
        written = float(header[0])
        checked_at = header[1] if len(header) > 1 else None
    except (IndexError, ValueError):
        return {"state": "stale", **empty}
    checks = []
    for line in lines[1:]:
        parts = line.split()
        if len(parts) != 4 or parts[3] not in ("ok", "BAD"):
            continue
        name, expected, actual, verdict = parts
        checks.append({
            "name": name, "expected": expected, "actual": actual, "ok": verdict == "ok",
            "critical": name in CRITICAL, "effect": CRITICAL.get(name, ""),
        })
    age = max(0.0, now - written)
    bad = [c for c in checks if not c["ok"]]
    if age > STALE_AFTER_SECONDS:
        state = "stale"
    else:
        state = "drift" if bad else "ok"
    return {"state": state, "checks": checks, "bad": bad, "age_seconds": int(age), "checked_at": checked_at}


def describe_bad(bad: list[dict]) -> str:
    return "; ".join(f"{c['name']} is {c['actual']}, should be {c['expected']}" for c in bad)


def check_once(conn, previous_state: str | None, path: Path | None = None, now: float | None = None) -> str:
    """Logs an event if settings just drifted or just came back, and returns the
    current state for the next call. A "stale" report changes nothing (that is the
    diagnostic poller's own status to report), so drift -> stale -> drift stays one
    open incident. The first check after the dashboard starts counts existing drift
    as new."""
    current = status(path, now)
    state = current["state"]
    if state == "drift" and previous_state != "drift":
        critical = any(c["critical"] for c in current["bad"])
        system_events.log_event(
            conn, EVENT_SOURCE, "error",
            f"Host tuning drifted ({len(current['bad'])} setting(s)): {describe_bad(current['bad'])}. "
            "Re-apply with: sudo systemctl restart optigate-nic-tuning.service"
            + (" -- urgent: the conntrack settings affect every download" if critical else ""),
        )
    elif state == "ok" and previous_state == "drift":
        system_events.log_event(conn, EVENT_SOURCE, "recovery", "Host tuning is back to the expected values")
    if state in ("stale", "not_installed") and previous_state == "drift":
        return "drift"  # keep the incident open until the report shows it fixed
    return state


def start(
    path: Path | None = None,
    interval: float = DEFAULT_INTERVAL_SECONDS,
    stop_event: threading.Event | None = None,
) -> threading.Thread:
    """Runs check_once() every `interval` seconds on a daemon thread with its own
    DB connection. A failed check is logged and retried next cycle."""
    stop = stop_event or threading.Event()

    def _loop() -> None:
        conn = None
        state = None
        try:
            while True:
                try:
                    if conn is None:
                        conn = db.get_conn()
                    state = check_once(conn, state, path)
                except Exception:
                    log.exception("host tuning check failed -- retrying next cycle")
                if stop.wait(interval):
                    break
        finally:
            if conn is not None:
                conn.close()

    thread = threading.Thread(target=_loop, name="host-tuning-status", daemon=True)
    thread.stop_event = stop  # type: ignore[attr-defined]
    thread.start()
    return thread
