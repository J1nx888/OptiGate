#!/usr/bin/env python3
"""One push alert to the parents from a controller loop (internal #214). Tapping
it opens a page of the dashboard, Integrations > Away from home unless the
loop names another; the message names no device, since ntfy's server sees it."""
from __future__ import annotations

import sqlite3
from typing import Callable

import system_events
from household_origins import HouseholdOrigins
from ntfy_sender import NtfyError, NtfySender


class ParentAlert:
    """Sends for one loop; a failure is a system event under its `source`."""

    def __init__(
        self,
        source: str,
        sender_for: Callable[[sqlite3.Connection], NtfySender] = NtfySender.from_settings,
        dashboard_url: str | None = None,
        page: Callable[[HouseholdOrigins], str] = lambda origins: origins.away_from_home,
    ) -> None:
        """`dashboard_url`: DASHBOARD_URL, for the dashboard's port; `page`: the address tapping it opens."""
        self._source = source
        self._sender_for = sender_for
        self._dashboard_url = dashboard_url
        self._page = page

    def send(self, conn: sqlite3.Connection, message: str) -> bool:
        """Whether `message` was delivered."""
        try:
            self._sender_for(conn).send(message, self._page(HouseholdOrigins.for_household(conn, self._dashboard_url)))
        except NtfyError as exc:
            system_events.log_event(conn, self._source, "error", str(exc))
            return False

        return True
