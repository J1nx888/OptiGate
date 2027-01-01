"""Health -> Interception -> DNS server card and the Overview's "dns" area
(docs/server/technitium.md, "Health and statistics"): whether Technitium
answers, the OptiGate DNS App's status.json, and whether the policy the
controller last wrote is in force. Judged by common/dns_status.py, the rules the
controller's dns_server events use; the controller's Technitium-trouble alert
(common/technitium_alert.py) comes with it."""
from __future__ import annotations

import sqlite3
from datetime import datetime

import dns_layout
import dns_status
import dns_versions
import technitium_alert
from services.timefmt import iso_utc, iso_utc_dt
from technitium_client import TechnitiumClient

# Where the optigate_dns volume is mounted; tests point it at a temp folder.
DNS_DIR = dns_layout.DEFAULT_DIR

SKIPPED_REGEX_SHOWN = 20

RUNNING = "running"
NOT_RUNNING = "not_running"
TOKEN_MISSING = "token_missing"
SKIPPED_REGEX = "skipped_regex"
EVENTS_DROPPED = "events_dropped"

# Each card state's tone on Health -> Overview (services/health.health_summary).
TONES = {
    RUNNING: "ok",
    NOT_RUNNING: "off",
    dns_status.POLICY_PENDING: "warn",
    TOKEN_MISSING: "warn",
    SKIPPED_REGEX: "warn",
    EVENTS_DROPPED: "warn",
    dns_status.UNREACHABLE: "bad",
    dns_status.STATUS_MISSING: "bad",
    dns_status.STATUS_STALE: "bad",
    dns_status.POLICY_ERROR: "bad",
    dns_status.NO_POLICY: "bad",
}


class DnsServerCard:
    """The DNS server card, from one DnsServerCheck."""

    def __init__(self, check: dns_status.DnsServerCheck, configured: bool, controller_up: bool) -> None:
        self._check = check
        self._configured = configured
        self._controller_up = controller_up

    def state(self) -> str:
        """One of TONES' keys. Technitium down, or a plugin that stopped
        reporting, is a fault even without interception (the box resolves
        through Technitium); everything about the policy is "not_running"
        while the controller, which writes it, isn't running. With the
        controller, a token the dashboard can't read comes after the DNS
        server's own problems: the server may filter fine, but OptiGate
        can't ask it (without it, the card's server line says so)."""
        problem = self._check.problem()
        if problem in (dns_status.UNREACHABLE, dns_status.STATUS_STALE):
            return problem
        if not self._controller_up:
            return NOT_RUNNING
        if problem is not None:
            return problem
        if not self._configured:
            return TOKEN_MISSING

        status = self._check.status  # fresh: anything else was a problem above
        if status.skipped_regex:
            return SKIPPED_REGEX
        if status.events_dropped:
            return EVENTS_DROPPED
        return RUNNING

    def to_json(self) -> dict:
        status = self._check.status
        skipped = status.skipped_regex if status else []
        state = self.state()
        return {
            "state": state,
            "tone": TONES[state],
            "configured": self._configured,
            "technitium_reachable": self._check.reachable,
            "status": self._check.freshness(),
            "at": iso_utc_dt(status.at) if status else None,
            "started_at": iso_utc(status.started_at) if status else None,
            "plugin_version": status.plugin_version if status else None,
            "policy_version": status.policy_version if status else None,
            "policy_applied": self._check.policy_applied(),
            "policy_error": status.policy_error if status else None,
            "counters": status.counters if status else None,
            "skipped_regex": skipped[:SKIPPED_REGEX_SHOWN],
            "skipped_regex_count": len(skipped),
            "events_dropped": status.events_dropped if status else 0,
        }


class DnsHealthView:
    """GET /health's `dns`, built from explicit keys (the API contract), with the Technitium release
    that runs and the last switch (common/dns_versions.py), and the Technitium-trouble alert."""

    def __init__(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        self._conn = conn
        self._now = now

    @staticmethod
    def reachable(client: TechnitiumClient | None) -> bool | None:
        """Whether Technitium answers its API health check; None without a client, which needs a
        usable token (not asked)."""
        return None if client is None else dns_status.answers(client)

    def to_json(self, *, configured: bool, reachable: bool | None, controller_up: bool) -> dict:
        check = dns_status.DnsServerCheck.load(self._conn, DNS_DIR, reachable, self._now)
        view = DnsServerCard(check, configured, controller_up).to_json()
        view["technitium"] = dns_versions.VersionStatus.load(self._conn).health_json(self._now)
        view["alert"] = self._alert()
        return view

    def _alert(self) -> dict | None:
        """The stored alert; an unreadable one is none (the card's own state still shows the fault)."""
        try:
            alert = technitium_alert.Alert.stored(self._conn)
        except sqlite3.Error:
            return None
        return alert.to_json() if alert else None
