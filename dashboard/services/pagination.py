"""Page/per-page parsing shared by every paginated list (was
dashboard._parse_pagination and LIST_PAGE_SIZE_OPTIONS).

A real subscription list can run past 900,000 rows (see
idx_category_domains_pattern's own comment in db.py), so lists are
paginated server-side. Every paginated list on the site (Devices, Domains,
Categories, a user's own Assigned sites, and the API) shares this parsing
and options list, so they all behave identically rather than each page
inventing its own page-size choices."""
from __future__ import annotations

import math
from dataclasses import dataclass

LIST_PAGE_SIZE_OPTIONS = [25, 50, 100, 250]
DEFAULT_LIST_PAGE_SIZE = 50


def parse_pagination(args, *, default_per_page: int, options: list[int]) -> tuple[int, int]:
    """Parses `?page=`/`?per_page=` into a validated (page, per_page) pair
    -- page defaults to 1 and is clamped to >=1 (a stale bookmark/back-
    button to page 0 or a negative number doesn't become a SQL OFFSET of
    the wrong sign); per_page falls back to `default_per_page` unless the
    request asked for one of the real `options` specifically, so a
    hand-edited URL can't ask for an arbitrary (e.g. huge) page size."""
    try:
        page = int(args.get("page", "1"))
    except (TypeError, ValueError):
        page = 1
    page = max(1, page)
    try:
        per_page = int(args.get("per_page", str(default_per_page)))
    except (TypeError, ValueError):
        per_page = default_per_page
    if per_page not in options:
        per_page = default_per_page
    return page, per_page


@dataclass(frozen=True)
class PageInfo:
    page: int
    per_page: int
    total: int

    @property
    def total_pages(self) -> int:
        return max(1, math.ceil(self.total / self.per_page))

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.per_page

    @classmethod
    def clamp(cls, page: int, per_page: int, total: int) -> "PageInfo":
        """page clamped to [1, total_pages], like every legacy list does."""
        info = cls(page, per_page, total)
        return cls(min(page, info.total_pages), per_page, total)

    def to_json(self) -> dict:
        return {
            "page": self.page,
            "per_page": self.per_page,
            "total": self.total,
            "total_pages": self.total_pages,
            "per_page_options": LIST_PAGE_SIZE_OPTIONS,
        }
