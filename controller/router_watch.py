#!/usr/bin/env python3
"""Tells the parents when the router answers with another hardware address (internal #823): devices that join
aren't filtered until someone confirms the new router. One Events row and one push for each change, and
only once two looks in a row found it, so one odd answer alarms nobody. A push that fails is logged by
ParentAlert and not sent again: Health and Home keep showing the problem."""
from __future__ import annotations

import sqlite3

import system_events
from parent_alert import ParentAlert
from periodic import PeriodicTask
from router_change import RouterChange

EVENT_SOURCE = "router_change"
CHECK_SECONDS = 30.0

ROUTER_CHANGED = "OptiGate: your router looks different. New devices aren't filtered until you check it."
_EVENT = (
    "The router answers with a different hardware address than the one OptiGate was set up with, so devices that "
    "join now aren't filtered. If you replaced the router, empty GATEWAY_MAC in .env and run setup.sh again. "
    "If you didn't, another device may be posing as the router."
)


class RouterWatch:
    """Policy: when a changed router is worth an alert."""

    def __init__(self, parents: ParentAlert) -> None:
        self._parents = parents
        self._seen_last_time = False
        # The device list in force when the parents were told: a later one means the router was right again.
        self._told_at_generation: int | None = None

    def check(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT mode, fail_open_reason, applied_generation FROM interception_runtime WHERE singleton_id = 1"
        ).fetchone()
        changed = row is not None and row["mode"] == "fail_open" and RouterChange.named_in(row["fail_open_reason"])
        seen_twice = changed and self._seen_last_time
        self._seen_last_time = changed

        if not seen_twice or row["applied_generation"] == self._told_at_generation:
            return

        self._told_at_generation = row["applied_generation"]
        system_events.log_event(conn, EVENT_SOURCE, "error", _EVENT)
        self._parents.send(conn, ROUTER_CHANGED)

    @classmethod
    def run_loop(cls, dashboard_url: str | None = None, on_error=None, on_success=None) -> PeriodicTask:
        """Runs check() on its own thread with its own DB connection."""
        parents = ParentAlert(EVENT_SOURCE, dashboard_url=dashboard_url, page=lambda origins: origins.health)
        return PeriodicTask.with_connection(
            CHECK_SECONDS, cls(parents).check, thread_name="router-watch", on_error=on_error, on_success=on_success
        )
