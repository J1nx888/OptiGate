#!/usr/bin/env python3
"""Keeps the endpoint's name on deSEC pointing at the home connection
(internal #214, common/ddns.py).

Every cycle is a cheap look at the settings. The public address is checked
at most every CHECK_EVERY, which stays inside deSEC's limit for its check
service (3 a minute), and the record is updated only when the address or
the name changed, or REFRESH_EVERY has passed, which stays inside the limit
for updates (2 every 2 minutes). Saving a new token clears the status, so
the next cycle checks at once.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable

from ddns import DdnsError, DdnsSettings, DdnsStatus, DesecClient
from periodic import PeriodicTask

CHECK_EVERY = timedelta(minutes=5)
REFRESH_EVERY = timedelta(hours=24)


class DynamicDns:
    """Policy: when to check the address and when to update the name."""

    def __init__(
        self,
        client_for: Callable[[str], DesecClient] = DesecClient,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._client_for = client_for
        self._clock = clock

    def sync(self, conn: sqlite3.Connection) -> None:
        """Raises DdnsError after recording it, so the loop reports it."""
        settings = DdnsSettings(conn)
        name = settings.name()
        token = settings.token()

        if not name or not settings.valid_token(token):
            return

        now = self._clock()
        status = DdnsStatus.load(conn)

        if status.name == name and status.checked_at > self._stamp(now - CHECK_EVERY):
            return

        at = self._stamp(now)
        client = self._client_for(token)

        try:
            address = client.public_address()

            if self._current(status, name, str(address), now):
                status.checked(name, at).save(conn)
                return

            client.update(name, address)
        except DdnsError as exc:
            status.checked(name, at, str(exc)).save(conn)
            raise

        status.updated(name, str(address), at).save(conn)

    def _current(self, status: DdnsStatus, name: str, address: str, now: datetime) -> bool:
        return (
            status.name == name
            and status.address == address
            and not status.error
            and status.updated_at > self._stamp(now - REFRESH_EVERY)
        )

    @staticmethod
    def _stamp(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def run_loop(cls, interval: float, on_error=None, on_success=None) -> PeriodicTask:
        """Runs sync() on its own thread with its own DB connection."""
        return PeriodicTask.with_connection(
            interval, cls().sync, thread_name="ddns-sync", on_error=on_error, on_success=on_success
        )
