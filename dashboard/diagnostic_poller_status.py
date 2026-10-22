"""Watches the host's diagnostic poller (diagnostic-poller/, internal #32).

The poller is a systemd service on the host, outside every container. It
writes `<epoch seconds> <ISO time> <interface>` to a heartbeat file every
10 seconds; docker-compose.yml bind-mounts that directory read-only at
/diagnostics. This module turns the heartbeat's age into a status for the
Health page, and a background thread records a `system_events` row when
the poller stops (and when it comes back) -- the ad-hoc script it replaced
died silently and nobody noticed for 13 hours.

Deliberately one event per transition, not one per check: a poller that
stays down overnight should leave two clear rows (stopped, recovered), not
hundreds. The Health card shows how long it has been down."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import db
import system_events

log = logging.getLogger("diagnostic_poller_status")

HEARTBEAT_PATH = Path(os.environ.get("OG_DIAGNOSTICS_DIR", "/diagnostics")) / "heartbeat"
# Six missed heartbeats.
STALE_AFTER_SECONDS = 60
DEFAULT_INTERVAL_SECONDS = 60.0
EVENT_SOURCE = "diagnostic_poller"


def status(path: Path | None = None, now: float | None = None) -> dict:
    """{"state": "running" | "stale" | "not_installed", "age_seconds",
    "last_heartbeat", "interface"}. "not_installed" means there has never
    been a heartbeat (the service isn't installed, e.g. on a non-Linux
    host); an unreadable or garbled file counts as stale, not missing."""
    now = time.time() if now is None else now
    path = HEARTBEAT_PATH if path is None else path
    try:
        text = path.read_text(encoding="utf-8").split()
    except FileNotFoundError:
        return {"state": "not_installed", "age_seconds": None, "last_heartbeat": None, "interface": None}
    except OSError:
        text = []
    try:
        beat = float(text[0])
    except (IndexError, ValueError):
        return {"state": "stale", "age_seconds": None, "last_heartbeat": None, "interface": None}
    age = max(0.0, now - beat)
    return {
        "state": "running" if age <= STALE_AFTER_SECONDS else "stale",
        "age_seconds": int(age),
        "last_heartbeat": text[1] if len(text) > 1 else None,
        "interface": text[2] if len(text) > 2 else None,
    }


def describe_age(seconds: int | None) -> str:
    if seconds is None:
        return "unknown"
    if seconds < 120:
        return f"{seconds} seconds"
    if seconds < 7200:
        return f"{seconds // 60} minutes"
    if seconds < 172800:
        return f"{seconds // 3600} hours"
    return f"{seconds // 86400} days"


def check_once(conn, previous_state: str | None, path: Path | None = None, now: float | None = None) -> str:
    """Logs an event if the poller just stopped or just came back, and
    returns the current state for the next call. The first check after
    the dashboard starts counts a stale poller as "just stopped", so a
    poller that died while the dashboard was down is still reported."""
    current = status(path, now)
    state = current["state"]
    if state == "stale" and previous_state != "stale":
        system_events.log_event(
            conn, EVENT_SOURCE, "error",
            f"Diagnostic poller stopped: no heartbeat for {describe_age(current['age_seconds'])} "
            "(systemctl status optigate-diagnostic-poller on the host)",
        )
    elif state == "running" and previous_state == "stale":
        system_events.log_event(conn, EVENT_SOURCE, "recovery", "Diagnostic poller is running again")
    return state


def start(
    path: Path | None = None,
    interval: float = DEFAULT_INTERVAL_SECONDS,
    stop_event: threading.Event | None = None,
) -> threading.Thread:
    """Runs check_once() every `interval` seconds on a daemon thread with
    its own DB connection. A failed check (e.g. "database is locked") is
    logged and retried next cycle."""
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
                    log.exception("diagnostic poller check failed -- retrying next cycle")
                if stop.wait(interval):
                    break
        finally:
            if conn is not None:
                conn.close()

    thread = threading.Thread(target=_loop, name="diagnostic-poller-status", daemon=True)
    thread.stop_event = stop  # type: ignore[attr-defined]
    thread.start()
    return thread
