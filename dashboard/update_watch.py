"""The update notice's background loop (internal #749): asks GitHub for the newest
release when it's due (services/updates.py UpdateCheck), and records on the
Events page how each upgrade the host's service ran ended."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import db
import system_events
from periodic import PeriodicTask
from services.release_check import ReleaseCheckError
from services.updates import FINAL_PHASES, GO_BACK, HostUpgrade, UpdateCheck

INTERVAL_SECONDS = 600.0
EVENT_SOURCE = "updates"
SEEN_SETTING = "update_job_seen"

_SEVERITY = {"done": "info", "failed": "error", "refused": "error"}


class JobEvents:
    """One event for each finished upgrade or go back, written once."""

    def __init__(self, host: HostUpgrade | None = None) -> None:
        self._host = host or HostUpgrade()

    def record(self, conn: sqlite3.Connection, job: dict | None) -> None:
        if job is None or job["phase"] not in FINAL_PHASES or not job["request_id"]:
            return

        seen = f"{job['request_id']}:{job['phase']}"
        if db.get_setting(conn, SEEN_SETTING) == seen:
            return

        system_events.log_event(conn, EVENT_SOURCE, _SEVERITY[job["phase"]], self._message(job), job["detail"] or None)
        db.set_setting(conn, SEEN_SETTING, seen)

    @staticmethod
    def _message(job: dict) -> str:
        going_back = job["action"] == GO_BACK
        version = job["to_version"] or "?"
        if job["phase"] == "done":
            return f"Went back to OptiGate {version}" if going_back else f"Upgraded to OptiGate {version}"
        if job["phase"] == "refused":
            return "The upgrade service didn't act on the request"
        return f"Going back to OptiGate {version} failed" if going_back else f"The upgrade to OptiGate {version} failed"


class UpdateWatch:
    """Each cycle: the GitHub check when due, then the last upgrade's outcome."""

    def __init__(self, check: UpdateCheck | None = None, events: JobEvents | None = None,
                 host: HostUpgrade | None = None) -> None:
        self._host = host or HostUpgrade()
        self._check = check or UpdateCheck(self._host)
        self._events = events or JobEvents(self._host)

    def cycle(self, conn: sqlite3.Connection) -> None:
        self._events.record(conn, self._host.job(datetime.now(timezone.utc)))
        try:
            self._check.run(conn)
        except ReleaseCheckError:
            # Already on the card, and tried again tomorrow. Not a loop failure:
            # the next cycle runs no check, so it would read as a recovery.
            pass

    def start(self) -> PeriodicTask:
        on_error, on_success = system_events.failure_recovery_callbacks(EVENT_SOURCE)
        return PeriodicTask.with_connection(INTERVAL_SECONDS, self.cycle, thread_name="update-watch",
                                            on_error=on_error, on_success=on_success, first_cycle_always=True)
