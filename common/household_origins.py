"""The two web addresses of an OptiGate household (internal #174):

  kids       https://optigate.home        the Troubleshooting Page, the
                                          Kids Dashboard and the Watch page
                                          (kids-tls, port 443)
  dashboard  https://optigate.home:8787   the admin dashboard (dashboard-tls)

Separate origins, so a kids' page can never reach an admin session.
"""
from __future__ import annotations

import os
import sqlite3
from urllib.parse import urlsplit

import db

DEFAULT_DASHBOARD_PORT = 8787


class HouseholdOrigins:
    def __init__(self, hostname: str, dashboard_url: str = "") -> None:
        if not hostname:
            raise ValueError("a household has a host name")

        self._hostname = hostname.lower().rstrip(".")
        self._dashboard_port = self._port_of(dashboard_url)

    @classmethod
    def for_household(cls, conn: sqlite3.Connection, dashboard_url: str | None = None) -> "HouseholdOrigins":
        url = os.environ.get("DASHBOARD_URL", "") if dashboard_url is None else dashboard_url

        return cls(db.optigate_hostname(conn), url)

    @staticmethod
    def _port_of(dashboard_url: str) -> int:
        try:
            return urlsplit(dashboard_url).port or DEFAULT_DASHBOARD_PORT
        except ValueError:
            return DEFAULT_DASHBOARD_PORT

    @property
    def kids(self) -> str:
        return f"https://{self._hostname}"

    @property
    def blocked_page(self) -> str:
        """Where Squid sends a device whose request it refused
        (proxy/entrypoint.sh, internal #209)."""
        return f"{self.kids}/blocked"

    @property
    def certificate(self) -> str:
        """Plain http: a device fetches the certificate before it can
        trust the HTTPS origin."""
        return f"http://{self._hostname}/ca-cert"

    @property
    def dashboard(self) -> str:
        if self._dashboard_port == 443:
            return f"https://{self._hostname}"

        return f"https://{self._hostname}:{self._dashboard_port}"

    @property
    def away_from_home(self) -> str:
        """The admin page a parent's away-from-home alert opens (internal #214)."""
        return f"{self.dashboard}/app/integrations/away-from-home"

    @property
    def health(self) -> str:
        """The admin page an alert about the box itself opens."""
        return f"{self.dashboard}/app/system?tab=health"

    def device_page(self, device_id: int, part: str = "") -> str:
        """A device's admin page, which a managed phone's alerts open (internal #214
        Phase 2); `part` opens one of its groups (internal #684)."""
        page = f"{self.dashboard}/app/devices/{device_id}"

        return f"{page}#{part}" if part else page
