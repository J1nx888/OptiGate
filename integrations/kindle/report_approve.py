"""A refused Kindle book on the Report and on the Kids Dashboard
(dashboard/services/report.py's FOLDER_APPROVERS). The row's series_id is
the book's ID, from the proxy check (proxy.py).

"For this person" approves the book for the person the row is theirs; "for
everyone" for every person Amazon Kindle is switched on for. A book
without a title can be given one on the admin page.
"""
from __future__ import annotations

import integration_registry as registry
from services.result import Notice, ServiceError

from og_integrations.kindle.admin import KEY, KindleAdmin
from og_integrations.kindle.decision import REFUSALS, SAMPLE_NOT_APPROVED, Approvals
from og_integrations.kindle.paths import BookId
from og_integrations.kindle.titles import Titles

REASONS = frozenset(REFUSALS)


def approve(conn, row, scope: str) -> Notice:
    book = row["series_id"]
    if not BookId.is_id(book):
        raise ServiceError("kindle.report.no_book", "This refusal doesn't name a Kindle book; there's nothing to "
                           "approve.")

    if scope == "user":
        return KindleAdmin(conn).approve(book, {row["user_id"]})
    if scope == "global":
        people = set(registry.people_switched_on(conn, KEY))
        if not people:
            raise ServiceError("kindle.report.nobody_on", "Amazon Kindle isn't switched on for anyone.")
        return KindleAdmin(conn).approve(book, people)
    raise ServiceError("kindle.report.needs_person", "Kindle books are approved for a person, not a device.")


def kid_block(conn, row, user_id: int | None) -> dict | None:
    """The cause a refused book still shows on the Kids Dashboard, or None
    once nothing refuses it. `name` is empty for a book nobody could name."""
    if not registry.enabled_for_user(conn, KEY, user_id):
        return None
    if Approvals(conn).approved(user_id, row["series_id"]):
        return None

    detail = "sample" if row["reason"] == SAMPLE_NOT_APPROVED else "book"
    return {"kind": "integration", "integration": KEY, "name": Titles(conn).of_refusal(row), "detail": detail}


def block_page_text(conn, row) -> tuple[str, str]:
    """What the block page says about a refused book, or a sample of one."""
    title = Titles(conn).of_refusal(row)
    book = f"“{title}”" if title else "This"
    return f"{book} isn't a book you're allowed yet.", "Ask a parent if you'd like to read it."
