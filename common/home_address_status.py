#!/usr/bin/env python3
"""What the controller's last look at the home's internet address found
(controller/home_address.py), which the dashboard reads too.

Stdlib only, like common/tunnel.py.
"""
from __future__ import annotations

import ipaddress
import json
import sqlite3
from dataclasses import asdict, dataclass, replace

import db

STATUS_SETTING = "home_address_status"


def address_of(endpoint: str | None) -> str | None:
    """The endpoint's host when it is an IPv4 address."""
    host = (endpoint or "").rpartition(":")[0]
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        return None


@dataclass(frozen=True)
class HomeAddressStatus:
    """Model: `own` is the endpoint's address while it was the home's,
    `seen` a different one waiting for its second sighting, `alert_due` a
    change the parents haven't been told of. `checked_at` is a
    db.now_iso() stamp."""

    own: str = ""
    seen: str = ""
    checked_at: str = ""
    alert_due: bool = False

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> HomeAddressStatus:
        """A missing or damaged value reads as never checked."""
        try:
            stored = json.loads(db.get_setting(conn, STATUS_SETTING) or "{}")
        except ValueError:
            return cls()

        if not isinstance(stored, dict):
            return cls()

        return cls(
            own=str(stored.get("own") or ""),
            seen=str(stored.get("seen") or ""),
            checked_at=str(stored.get("checked_at") or ""),
            alert_due=stored.get("alert_due") is True,
        )

    def save(self, conn: sqlite3.Connection) -> None:
        db.set_setting(conn, STATUS_SETTING, json.dumps(asdict(self), sort_keys=True))

    @classmethod
    def check_again(cls, conn: sqlite3.Connection) -> None:
        """The next cycle checks at once; the rest is kept."""
        replace(cls.load(conn), checked_at="").save(conn)
