"""One ntfy alert to the parents that opens a device's page (internal #214
Phase 2): a child's app waiting for approval, or a request for more time."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable

import system_events
from household_origins import HouseholdOrigins
from ntfy_sender import NtfyError, NtfySender


# The parts of a managed phone's page an alert opens: the names in
# spa/src/pages/devices/sections.ts (internal #684).
SCREEN_TIME_PART = "screen-time"
APPS_PART = "apps"
SAFETY_PART = "safety"
SAFETY_ALERTS_PART = "safety-alerts"


class DeviceAlerts:
    """Sends the alert; a failure is a system event under `event_source`."""

    def __init__(self, event_source: str, sender_for: Callable[[sqlite3.Connection], NtfySender] | None = None,
                 dashboard_url: str | None = None) -> None:
        self._event_source = event_source
        self._sender_for = sender_for or NtfySender.from_settings
        self._dashboard_url = os.environ.get("DASHBOARD_URL", "") if dashboard_url is None else dashboard_url

    def ready(self, conn: sqlite3.Connection) -> bool:
        """Whether pushes are set up at all."""
        return self._sender_for(conn).configured()

    def send(self, conn: sqlite3.Connection, device_id: int, message: str, part: str = "") -> bool:
        """Whether the alert was delivered."""
        try:
            page = HouseholdOrigins.for_household(conn, self._dashboard_url).device_page(device_id, part)
            self._sender_for(conn).send(message, page)
        except NtfyError as exc:
            system_events.log_event(conn, self._event_source, "error", str(exc))
            return False

        return True
