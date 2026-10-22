"""What AdGuard's own lists decide for one device (internal #208).

site_policy.SitePolicy answers from OptiGate's tables. A category too
large to be written as rules is subscribed in AdGuard as a list, and
AdGuard has lists of its own (advertising, trackers, malware); neither is
in those tables. AdGuard's "check host" call answers for them, for one
client address, without resolving the name and without a query-log entry.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import adguard_client
import adguard_report_sync
import db
import stored_secrets

KIND_CATEGORY = "category"
KIND_SAFETY_FILTER = "safety_filter"


@dataclass(frozen=True)
class ListBlock:
    """A block by a list: one of the household's own categories (its
    name), or a safety filter."""

    kind: str
    name: str = ""


class FilterListsUnavailable(Exception):
    """AdGuard did not answer."""


class FilterLists:
    # A child is waiting on the answer.
    TIMEOUT = 2.0

    def __init__(self, conn: sqlite3.Connection, client_ip: str) -> None:
        self._conn = conn
        self._client_ip = client_ip
        self._url = db.get_setting(conn, "adguard_url", "")
        self._username = db.get_setting(conn, "adguard_username", "admin")
        self._password = stored_secrets.get_secret(conn, "adguard_password") if self._url else ""
        self._unavailable = False
        self._filters: dict[int, dict] | None = None

    @property
    def consulted(self) -> bool:
        """Whether there is an AdGuard to ask."""
        return bool(self._url and self._password)

    def block(self, host: str) -> ListBlock | None:
        """The list that blocks `host` for this device, or None. Raises
        FilterListsUnavailable when AdGuard cannot be asked; after one
        failure it is not asked again."""
        if not self.consulted:
            return None

        answer = self._ask(lambda: adguard_client.check_host(
            self._url, self._username, self._password, host, client=self._client_ip, timeout=self.TIMEOUT))

        # A rewrite is one of OptiGate's own rules (SitePolicy's to
        # explain) or safe search, which blocks nothing.
        if answer["reason"] not in adguard_report_sync.NATIVE_BLOCK_REASONS:
            return None

        entry = {"reason": answer["reason"], "filterId": self._filter_id(answer)}

        if entry["filterId"] == adguard_report_sync.CUSTOM_RULES_FILTER_ID:
            return ListBlock(KIND_SAFETY_FILTER)

        reason, source = adguard_report_sync.native_block_source(self._conn, entry, self._filters_by_id())

        if reason == adguard_report_sync.CATEGORY_REASON:
            return ListBlock(KIND_CATEGORY, source)

        return ListBlock(KIND_SAFETY_FILTER)

    def _ask(self, call):
        if self._unavailable:
            raise FilterListsUnavailable()

        try:
            return call()
        except adguard_client.AdGuardError as exc:
            self._unavailable = True
            raise FilterListsUnavailable() from exc

    @staticmethod
    def _filter_id(answer: dict) -> int | None:
        rules = answer.get("rules")

        if isinstance(rules, list) and rules and isinstance(rules[0], dict):
            return rules[0].get("filter_list_id")

        return answer.get("filter_id")

    def _filters_by_id(self) -> dict[int, dict]:
        if self._filters is None:
            filters = self._ask(lambda: adguard_client.get_filters_status(
                self._url, self._username, self._password, timeout=self.TIMEOUT))
            self._filters = {f["id"]: f for f in filters if isinstance(f, dict) and "id" in f}

        return self._filters
