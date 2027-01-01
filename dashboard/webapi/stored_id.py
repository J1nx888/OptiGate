"""The ids a request can name: whole numbers SQLite can store."""
from __future__ import annotations

from werkzeug.routing import IntegerConverter

LARGEST_ID = 2**63 - 1


class StoredIdConverter(IntegerConverter):
    """An `<int:...>` in an address. One past the largest is no such page."""

    def __init__(self, url_map, *args, **kwargs) -> None:
        kwargs.setdefault("max", LARGEST_ID)
        super().__init__(url_map, *args, **kwargs)
