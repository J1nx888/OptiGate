"""The child's approved books on the Kids Dashboard's "My Content"
(dashboard/services/approved_lists.py)."""
from __future__ import annotations

from services.approved_source import AudienceSource

from og_integrations.kindle.covers import Cover
from og_integrations.kindle.kid_books import BOOK_APPROVALS
from og_integrations.kindle.links import BookTitle
from og_integrations.kindle.registry import INTEGRATION


class BookSource(AudienceSource):
    KEY = INTEGRATION.key
    APPROVALS = BOOK_APPROVALS

    def items(self, kind: str) -> list[dict]:
        hidden = self.removed_ids()
        rows = self._conn.execute(
            "SELECT b.asin, b.title FROM kd_approvals a JOIN kd_books b ON b.asin = a.asin WHERE a.user_id = ?",
            (self._device.user_id,),
        ).fetchall()

        return self._by_title([
            self._item(kind, row["asin"], BookTitle.shown(row["asin"], row["title"]),
                       thumbnail_url=Cover.url(row["asin"]), hidden=row["asin"] in hidden)
            for row in rows
        ])


SOURCE = BookSource
