#!/usr/bin/env python3
"""Follows the home connection's public address when the endpoint is an
IPv4 address rather than a name (docs/features/away-from-home.md, "When
the home address changes").

An internet provider can change the address at any time. The phones the
OptiGate app manages fetch the endpoint with every check-in and can reach
the box at its home address too, so once the setting is right they mend
themselves at home. VPN-only devices and admin phones need a new QR code,
so the parents are told.

The endpoint is only changed when it was the home's own address before: a
parent may have entered one the box doesn't see itself behind (a second
connection). A new address must also be seen twice in a row, so one odd
answer changes nothing.

A name is ddns_sync.py's job.
"""
from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Callable

import db
import system_events
import tunnel
from ddns import AddressCheck
from home_address_status import HomeAddressStatus, address_of
from parent_alert import ParentAlert
from periodic import PeriodicTask

EVENT_SOURCE = "home_address"
CHECK_EVERY = timedelta(minutes=5)

ADDRESS_CHANGED = "OptiGate: your home's internet address changed. Some devices may need a new QR code."


class HomeAddress:
    """Policy: when to check the address and when the endpoint follows it."""

    def __init__(
        self,
        check: AddressCheck,
        parents: ParentAlert,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._check = check
        self._parents = parents
        self._clock = clock

    def sync(self, conn: sqlite3.Connection) -> None:
        """Raises DdnsError when the address can't be checked, so the loop reports it."""
        endpoint = tunnel.endpoint(conn) if tunnel.enabled(conn) else None
        host = address_of(endpoint)
        if host is None:
            return

        now = self._clock()
        status = HomeAddressStatus.load(conn)
        if status.checked_at > self._stamp(now - CHECK_EVERY):
            return

        status = replace(status, checked_at=self._stamp(now))
        # Kept before the check, so a failing service isn't asked again every cycle.
        status.save(conn)

        found = str(self._check.public_address())
        if found == host:
            status = replace(status, own=host, seen="")
        elif status.own != host:
            status = replace(status, seen="")
        elif status.seen != found:
            status = replace(status, seen=found)
        elif self._follow(conn, endpoint, found):
            status = replace(status, own=found, seen="", alert_due=True)

        if status.alert_due and self._parents.send(conn, ADDRESS_CHANGED):
            status = replace(status, alert_due=False)

        status.save(conn)

    @staticmethod
    def _follow(conn: sqlite3.Connection, endpoint: str, address: str) -> bool:
        """False when a parent changed the endpoint meanwhile."""
        port = endpoint.rpartition(":")[2]

        with db.transaction(conn):
            if tunnel.endpoint(conn) != endpoint:
                return False

            db.set_setting(conn, tunnel.ENDPOINT_SETTING, tunnel.parse_endpoint(f"{address}:{port}"))

        system_events.log_event(
            conn, EVENT_SOURCE, "info",
            f"The home's internet address changed, so phones now use {address} instead of {endpoint.rpartition(':')[0]}. "
            "Phones with the OptiGate app pick it up at their next check-in, at home if they can't reach the box "
            "from outside. VPN-only devices and admin phones need a new QR code.",
        )
        return True

    @staticmethod
    def _stamp(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def run_loop(cls, interval: float, dashboard_url: str | None = None, on_error=None, on_success=None) -> PeriodicTask:
        """Runs sync() on its own thread with its own DB connection."""
        follower = cls(AddressCheck(), ParentAlert(EVENT_SOURCE, dashboard_url=dashboard_url))
        return PeriodicTask.with_connection(
            interval, follower.sync, thread_name="home-address", on_error=on_error, on_success=on_success
        )
