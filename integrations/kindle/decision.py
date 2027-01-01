"""Whether a switched-on person may have what a request asks for (internal #612,
design "The table"). paths.py says what the request is; proxy.py writes
the log row; this module decides.

Every book a request names must be approved for the person. Approvals are
read from the database each time, so a change applies to the next request.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from og_integrations.kindle.paths import KindleRequest, RequestKind

BOOK_APPROVED = "kd_book_approved"
BOOK_NOT_APPROVED = "kd_book_not_approved"
SAMPLE_NOT_APPROVED = "kd_sample_not_approved"
BAD_REQUEST = "kd_bad_request"
UNKNOWN_PATH = "kd_unknown_path"

# The refusals that name a book.
REFUSALS = (BOOK_NOT_APPROVED, SAMPLE_NOT_APPROVED)


@dataclass(frozen=True)
class BookVerdict:
    """A decided request: whether it passes, why, and the book when there
    is one. `reason` is None for an allowed request that isn't logged."""

    allowed: bool
    reason: str | None = None
    book: str | None = None
    title: str | None = None


class Approvals:
    """kd_approvals: what each person may read, and what it is called."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def approved(self, user_id: int | None, book: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM kd_approvals WHERE user_id = ? AND asin = ?", (user_id, book),
        ).fetchone()
        return row is not None

    def count(self, user_id: int | None) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM kd_approvals WHERE user_id = ?", (user_id,)).fetchone()[0]

    def title(self, book: str) -> str | None:
        """A parent's, else the one Amazon gave (titles.py)."""
        row = self._conn.execute(
            "SELECT title FROM (SELECT title, 0 AS place FROM kd_books WHERE asin = ? "
            "UNION ALL SELECT title, 1 FROM kd_lookups WHERE asin = ?) WHERE title != '' ORDER BY place LIMIT 1",
            (book, book),
        ).fetchone()
        return None if row is None else row["title"]


class BookPolicy:
    """Decides one person's request."""

    _PAGES = frozenset({RequestKind.READER_PAGE, RequestKind.SAMPLE_PAGE})
    _SAMPLES = frozenset({RequestKind.SAMPLE_PAGE, RequestKind.SAMPLE_CONTENT})

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._approvals = Approvals(conn)

    def decide(self, user_id: int | None, request: KindleRequest) -> BookVerdict:
        if request.kind is RequestKind.UNKNOWN:
            return BookVerdict(False, UNKNOWN_PATH)
        if request.kind is RequestKind.BAD:
            return BookVerdict(False, BAD_REQUEST)

        for book in request.books:
            if not self._approvals.approved(user_id, book):
                refused = SAMPLE_NOT_APPROVED if request.kind in self._SAMPLES else BOOK_NOT_APPROVED
                return BookVerdict(False, refused, book, self._approvals.title(book))

        if request.kind in self._PAGES:
            opened = request.books[0]
            return BookVerdict(True, BOOK_APPROVED, opened, self._approvals.title(opened))
        return BookVerdict(True)
