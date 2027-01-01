"""What the household's lists decide for one device (internal #208), as the OptiGate DNS App explains it.

site_policy.SitePolicy answers from OptiGate's own tables. A category the DNS App applies from its set file, and
the household's filter lists (advertising, trackers, malware), aren't in those tables; the App's explain query
(services/dns_explain.py) answers for them, for one client address, without resolving the name and without a
Report row.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

import dns_report_sync
from services.dns_explain import DEFAULT_QTYPE, DnsExplain, ExplainClient, ExplainLookup, ExplainRequest
from services.result import ServiceError

KIND_CATEGORY = "category"
KIND_SAFETY_FILTER = "safety_filter"


@dataclass(frozen=True)
class ListBlock:
    """A block by a list: one of the household's own categories (its name), or a safety filter."""

    kind: str
    name: str = ""
    category_id: int | None = field(default=None, compare=False)


class FilterListsUnavailable(Exception):
    """The DNS App did not explain the name."""


class FilterLists:
    # A child is waiting on the answer.
    TIMEOUT = 2.0

    def __init__(self, conn: sqlite3.Connection, client_ip: str, lookup: ExplainLookup | None = None) -> None:
        self._conn = conn
        self._client = ExplainClient(client_ip if ExplainRequest.is_ipv4(client_ip) else None)
        self._explain = DnsExplain(conn, lookup if lookup is not None else ExplainLookup.from_env(self.TIMEOUT))
        self._unavailable = False

    @property
    def consulted(self) -> bool:
        """Whether the lists are asked: the DNS App always is."""
        return True

    def block(self, host: str) -> ListBlock | None:
        """The list that blocks `host` for this device, or None. Raises FilterListsUnavailable when the DNS App
        cannot be asked; after one failure it is not asked again."""
        if self._unavailable:
            raise FilterListsUnavailable()

        try:
            request = ExplainRequest(ExplainRequest.name_of(host), DEFAULT_QTYPE)
        except ServiceError:
            return None

        try:
            fields = self._explain.answer(request, self._client).fields
        except ServiceError as exc:
            self._unavailable = True
            raise FilterListsUnavailable() from exc

        # Only a block carries a reason. OptiGate's own rules (dns_hard_deny) are SitePolicy's to explain.
        reason = fields.get("reason")
        if reason == dns_report_sync.REASON_CATEGORY:
            category_id = int(fields["category"])
            return ListBlock(KIND_CATEGORY, self._category_name(category_id), category_id)
        if reason == dns_report_sync.REASON_NATIVE:
            return ListBlock(KIND_SAFETY_FILTER)
        return None

    def _category_name(self, category_id: int) -> str:
        row = self._conn.execute("SELECT name FROM categories WHERE id = ?", (category_id,)).fetchone()
        return row["name"] if row is not None else ""
