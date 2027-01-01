"""A request's path as the site is sent it, and whether it could be read as
another path (the internal planning notes). A check that goes by the
decoded path asks this first."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, unquote_to_bytes

from squid_helper import Field


@dataclass(frozen=True)
class SentPath:
    """The path without its query. `raw`: not decoded."""

    raw: str

    # Encoded more often than this, a path is refused unread.
    _MOST_DECODINGS = 8
    # "." and "/" in bytes UTF-8 forbids, which some servers still accept.
    _OVERLONG = (
        (unquote_to_bytes("%C0%AE"), b"."), (unquote_to_bytes("%E0%80%AE"), b"."),
        (unquote_to_bytes("%C0%AF"), b"/"), (unquote_to_bytes("%E0%80%AF"), b"/"),
    )
    _SEPARATOR = re.compile(r"[/\\]")
    _DOT_SEGMENTS = (".", "..")
    _ENCODED = re.compile("%[0-9A-Fa-f]{2}")
    _AMBIGUOUS = frozenset("\\;?#")

    @classmethod
    def of(cls, path: str) -> SentPath | None:
        """None when what Squid wrote isn't known."""
        return cls(path.raw.partition("?")[0]) if isinstance(path, Field) else None

    def has_dot_segment(self) -> bool:
        """In any reading of it."""
        settled = self._settled()
        if settled is None:
            return True
        return any(self._is_dots(segment) for segment in self._SEPARATOR.split(settled))

    def is_ambiguous(self) -> bool:
        """It holds something a site may read differently than it looks."""
        decoded = unquote(self.raw)
        return (self._ENCODED.search(decoded) is not None
                or any(char in self._AMBIGUOUS or self._is_control(char) for char in decoded))

    def _settled(self) -> str | None:
        """Decoded until nothing changes; None when that takes too long."""
        path = self.raw.encode()
        for _ in range(self._MOST_DECODINGS + 1):
            decoded = unquote_to_bytes(path)
            for spelled, plain in self._OVERLONG:
                decoded = decoded.replace(spelled, plain)

            if decoded == path:
                return path.decode(errors="replace")
            path = decoded
        return None

    @classmethod
    def _is_dots(cls, segment: str) -> bool:
        name = segment.partition(";")[0]
        return "".join(char for char in name if not char.isspace() and not cls._is_control(char)) in cls._DOT_SEGMENTS

    @staticmethod
    def _is_control(char: str) -> bool:
        return unicodedata.category(char) == "Cc"
