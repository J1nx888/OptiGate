"""The Technitium-trouble alert as it is stored: controller/technitium_sync.TroubleAlert raises and
clears it, Health shows it. The `dns_server_alert` setting and its JSON shape are kept from the
release before AdGuard was removed, which reads them after a rollback. The setting is this box's
live state, never restored from a backup (common/backup.py EXCLUDED_SETTINGS)."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

import db
import destination_check

ALERT_SETTING = "dns_server_alert"
EVENT_SOURCE = "dns_server"  # the same source as the DNS server's health events

LOOKUP_CHECK_NAME = "example.com"
PROBE_TIMEOUT = 2.0


@dataclass(frozen=True)
class Alert:
    problem: str   # a dns_status problem code
    message: str   # the text Health and the event show
    since: str     # db.now_iso() when it was raised

    def __post_init__(self) -> None:
        if not all(isinstance(value, str) and value for value in (self.problem, self.message, self.since)):
            raise ValueError("an alert needs its problem, message and time")

    def to_json(self) -> dict:
        return {"problem": self.problem, "message": self.message, "since": self.since}

    @classmethod
    def parse(cls, raw: str | None) -> "Alert | None":
        """None for a missing or unreadable value."""
        try:
            data = json.loads(raw or "")
            return cls(data["problem"], data["message"], data["since"])
        except (ValueError, TypeError, KeyError):
            return None

    @classmethod
    def stored(cls, conn: sqlite3.Connection) -> "Alert | None":
        """The stored alert, or None (none raised, or unreadable). Raises sqlite3.Error when the
        database can't be read."""
        return cls.parse(db.get_setting(conn, ALERT_SETTING))


class DnsProbe:
    """Whether a DNS port on this box answers one lookup (NOERROR or
    NXDOMAIN; SERVFAIL, a refusal or silence is False). The box's own
    lookups are never filtered or counted by the DNS App."""

    def __init__(self, timeout: float = PROBE_TIMEOUT) -> None:
        self._timeout = timeout

    def port_answers(self, port: int) -> bool:
        return destination_check.DnsLookup("127.0.0.1", port, self._timeout)(LOOKUP_CHECK_NAME) is not None
