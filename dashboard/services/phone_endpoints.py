"""Where a managed phone finds the box (docs/features/away-from-home.md,
"When the home address changes"), sent with every check-in."""
from __future__ import annotations

import os
import sqlite3

import tunnel
from optigate_rewrite import parse_block_page_ip


class PhoneEndpoints:
    """The public endpoint first, then the box's own address on the home
    network: a phone at home gets through there when the public one is wrong
    or the router can't loop it back."""

    def __init__(self, conn: sqlite3.Connection, dashboard_url: str | None = None,
                 tunnel_port: str | None = None) -> None:
        self._conn = conn
        self._dashboard_url = os.environ.get("DASHBOARD_URL", "") if dashboard_url is None else dashboard_url
        self._port = os.environ.get("TUNNEL_PORT", "") if tunnel_port is None else tunnel_port

    def policy(self) -> dict:
        """An app before this reads none of it."""
        home = parse_block_page_ip(self._dashboard_url)
        endpoints = [
            tunnel.endpoint(self._conn),
            f"{home}:{self._port or tunnel.DEFAULT_PORT}" if home else None,
        ]
        return {"endpoints": [endpoint for endpoint in endpoints if endpoint]}
