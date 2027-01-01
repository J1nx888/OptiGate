"""Approved books as the child sees them: who has which, and "New for you"
(internal #612 step B5, mockup approved 2026-11-30)."""
from __future__ import annotations

import sqlite3

from integration_news import IntegrationNews
from services.integration_audience import IntegrationAudience, PersonApprovals

from og_integrations.kindle.config import BOOK
from og_integrations.kindle.covers import Cover
from og_integrations.kindle.registry import INTEGRATION

BOOK_APPROVALS = PersonApprovals(
    INTEGRATION.key, BOOK,
    "SELECT a.user_id, a.asin AS target_id, b.title FROM kd_approvals a JOIN kd_books b ON b.asin = a.asin",
)


class KidBooks:
    """What a parent's change means for the children's own lists."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def announce(self, asin: str, title: str, user_ids: set[int]) -> None:
        """`user_ids` newly have the book. Runs inside the caller's write."""
        IntegrationNews.record(self._conn, INTEGRATION.key, user_ids, BOOK, asin, title, Cover.url(asin))

    def retitle(self, asin: str, title: str) -> None:
        """Runs inside the caller's write."""
        IntegrationNews.retitle(self._conn, INTEGRATION.key, BOOK, asin, title)

    def unhide(self, asin: str, user_ids: set[int]) -> None:
        """A book approved again is back on the list of a child who had
        removed it. A write of its own."""
        audience = IntegrationAudience(self._conn, BOOK_APPROVALS)

        for user_id in sorted(user_ids):
            if asin in audience.removed_ids(user_id):
                audience.put_back(user_id, asin)
