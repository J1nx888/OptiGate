"""A book's cover on Amazon's picture host (design "Covers"). OptiGate
never fetches it: the child's browser does. A book without one answers
with a 1-pixel picture."""
from __future__ import annotations

from og_integrations.kindle.config import COVER_HOST
from og_integrations.kindle.paths import BookId


class Cover:
    _PATH = "/images/P/{asin}.01._SCLZZZZZZZ_SX500_.jpg"

    @classmethod
    def url(cls, asin: str) -> str | None:
        return f"https://{COVER_HOST}{cls._PATH.format(asin=asin)}" if BookId.is_id(asin) else None
