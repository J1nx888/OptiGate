"""What a parent pastes to name a book (internal #612, design "Data"): a link to
it on Amazon, or its ID. Read from the text alone."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import SplitResult, parse_qs, unquote, urlsplit

from og_integrations.kindle.paths import BookId


class BookTitle:
    """A title as a parent gives it, on one line and of a sane length."""

    MAX_LENGTH = 200

    @classmethod
    def clean(cls, text: str) -> str:
        visible = "".join(" " if cls._is_control(char) else char for char in text)
        return " ".join(visible.split())[:cls.MAX_LENGTH].rstrip()

    @staticmethod
    def shown(asin: str, title: str | None) -> str:
        """What a book is called, with or without a title."""
        return title or f"Book {asin}"

    @staticmethod
    def _is_control(char: str) -> bool:
        return unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp")


@dataclass(frozen=True)
class PastedBook:
    """A book's ID, and the title its link's own words suggest ("" for none)."""

    asin: str
    title: str = ""

    _SHORT_HOSTS = frozenset({"a.co", "amzn.to", "amzn.com", "amzn.eu", "amzn.asia"})
    _SHOP = re.compile(r"(?:www\.|smile\.)?amazon\."
                       r"(?:ca|cn|co\.jp|co\.uk|com|com\.au|com\.br|com\.mx|de|es|fr|in|it|nl)")
    _READER = "read.amazon.com"
    _PRODUCT_PATH = re.compile(r"/(?:(?P<words>[^/]+)/)?(?:dp|gp/product)/(?P<asin>[^/]+)(?:/.*)?")
    _EDITION_WORDS = re.compile(r"(?: Kindle Edition| ebook)$", re.IGNORECASE)

    @classmethod
    def is_short_link(cls, text: str) -> bool:
        parts = cls._split(text)
        return parts is not None and parts.hostname in cls._SHORT_HOSTS

    @classmethod
    def read(cls, text: str) -> PastedBook | None:
        text = text.strip()
        if "/" not in text:
            # An ID holds a digit; a ten-letter word of a title doesn't.
            return cls._of(text) if any(char.isdigit() for char in text) else None

        parts = cls._split(text)
        if parts is None or parts.hostname is None:
            return None
        if parts.hostname == cls._READER:
            return cls._of(*parse_qs(parts.query).get("asin", [])[:1])
        if cls._SHOP.fullmatch(parts.hostname) is None:
            return None

        product = cls._PRODUCT_PATH.fullmatch(parts.path)
        return None if product is None else cls._of(product["asin"], product["words"] or "")

    @staticmethod
    def _split(text: str) -> SplitResult | None:
        text = text.strip()
        try:
            return urlsplit(text if "//" in text else f"https://{text}")
        except ValueError:
            return None

    @classmethod
    def _of(cls, asin: str = "", words: str = "") -> PastedBook | None:
        asin = asin.upper()
        if not BookId.is_id(asin):
            return None

        title = BookTitle.clean(unquote(words).replace("-", " "))
        return cls(asin, cls._EDITION_WORDS.sub("", title))
