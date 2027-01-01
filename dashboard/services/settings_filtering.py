"""Rules > Filters: SafeSearch and the blocked-site experience, and whether OptiGate's own
hostname answers (the troubleshooting status)."""
from __future__ import annotations

import logging
import os

import db
import dns_status
import optigate_rewrite
import safesearch_table
from services import dns_health
from services import health
from services.result import Notice, ServiceError

log = logging.getLogger("dashboard")

BLOCK_PAGE_MODES = ("redirect", "terminate")


# Settings -> Troubleshooting: whether OptiGate's own hostname answers.
REWRITE_LIVE = "live"
REWRITE_DNS_DOWN = "dns_down"
REWRITE_NO_DASHBOARD_URL = "no_dashboard_url"


class OptiGateRewrite:
    """The troubleshooting address <prefix>.home. The OptiGate DNS App answers it from policy.json's
    local_names, so it works when DASHBOARD_URL gives an address and the DNS server runs the newest
    policy, which only the interception profile's controller writes."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def status_view(self) -> dict:
        """{"status", "host", "address"}. Reads the database and the DNS App's status file only: no
        network call."""
        host = db.optigate_hostname(self._conn)
        address = optigate_rewrite.parse_block_page_ip(os.environ.get("DASHBOARD_URL"))
        if not address:
            return {"status": REWRITE_NO_DASHBOARD_URL, "host": host, "address": None}
        check = dns_status.DnsServerCheck.load(self._conn, dns_health.DNS_DIR, None)
        if check.problem() is not None or not health.interception_controller_is_up(self._conn):
            return {"status": REWRITE_DNS_DOWN, "host": host, "address": address}
        return {"status": REWRITE_LIVE, "host": host, "address": address}


class FilteringSettings:
    """The Filtering card."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        return {
            "safesearch_enabled": db.get_setting(self._conn, "safesearch_enabled", "0") == "1",
            "safesearch_engines": self._safesearch_engines(),
            "safesearch_exceptions": self._safesearch_exceptions(),
            "block_page_mode": db.get_setting(self._conn, "block_page_mode", "terminate"),
        }

    def update(self, *, safesearch_enabled: bool | None = None, block_page_mode: str | None = None,
               safesearch_engines: list[str] | None = None) -> Notice:
        """SafeSearch (the household switch and the engines it covers) and the blocked-site experience.
        What isn't given stays as it is: each has its own form, whose copy of the others may be old. An
        odd mode is refused, never read as the certificate-requiring one. Every check runs before the
        first write."""
        if block_page_mode is not None and block_page_mode not in BLOCK_PAGE_MODES:
            raise ServiceError("settings.filtering.bad_mode", "Invalid blocked-site experience option.",
                               field="block_page_mode")
        if safesearch_engines is not None:
            known = safesearch_table.shared().engines()
            unknown = [engine for engine in safesearch_engines if engine not in known]
            if unknown:
                raise ServiceError("settings.filtering.unknown_engine",
                                   f"{unknown[0]} isn't a search engine OptiGate knows.",
                                   params={"engine": unknown[0]}, field="safesearch_engines")
            # Stored in the table's order, whatever order the boxes were ticked in.
            db.set_setting(self._conn, safesearch_table.ENGINES_SETTING,
                           ",".join(engine for engine in known if engine in safesearch_engines))

        if safesearch_enabled is not None:
            db.set_setting(self._conn, "safesearch_enabled", "1" if safesearch_enabled else "0")
        if block_page_mode is not None:
            db.set_setting(self._conn, "block_page_mode", block_page_mode)
        self._conn.commit()
        if block_page_mode is None:
            return Notice("settings.filtering.saved_safesearch", "Saved.")
        return Notice("settings.filtering.saved",
                      "Saved. Blocked-site experience takes effect on the next new connection, no restart needed.")

    def _safesearch_exceptions(self) -> list[str]:
        """The people whose own choice differs from the household's, by name."""
        enabled = db.get_setting(self._conn, "safesearch_enabled", "0") == "1"
        return [row["display_name"] for row in self._conn.execute(
            "SELECT display_name FROM users WHERE safesearch = ? ORDER BY display_name COLLATE NOCASE",
            ("off" if enabled else "on",))]

    def _safesearch_engines(self) -> list[dict]:
        """The engine checkboxes. An unreadable or malformed table empties the list instead of failing the
        whole Settings view; the card then says so and saves without an engine choice, so the stored one
        stays (the controller's policy cycle fails on the same table and keeps the policy in force)."""
        try:
            table = safesearch_table.shared()
        except (OSError, ValueError) as error:
            log.warning("SafeSearch engine table unreadable, Settings shows no engines: %s", error)
            return []
        enabled = set(table.enabled_engine_ids(self._conn))
        return [{"id": engine_id, "label": engine["label"], "enabled": engine_id in enabled}
                for engine_id, engine in table.engines().items()]
