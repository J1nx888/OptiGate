"""A write's path as Discord is sent it (internal #140; capture K42 of internal #612).

The check allows what it doesn't recognise, so a spelling that could hide
a join from it is refused, never tidied up first.
"""
from __future__ import annotations

import re
import string
from dataclasses import dataclass
from urllib.parse import unquote, unquote_to_bytes


@dataclass(frozen=True)
class WritePath:
    """The path of a POST or PUT, not decoded, without its query."""

    raw: str

    _ESCAPE = re.compile(r"%(?:[0-9A-Fa-f]{2})?")
    # Encoded, these can spell or end a path; "@" and ":" are left out,
    # which Discord's own reaction paths encode.
    _MEANINGFUL = frozenset(string.ascii_letters + string.digits + " #%./;?\\")
    _MISPLACED = re.compile(r"//|[#\\]|[^!-~]|(?<=/)\.{1,2}(?=[/;]|$)")
    # The keycap "#" emoji in a reaction, the one known write that encodes one of them.
    _HASH_REACTION = re.compile(
        r"/api(?:/v[0-9]+)?/channels/[0-9]+/messages/[0-9]+/reactions/"
        r"%23(?:%EF%B8%8F)?%E2%83%A3(?:/[0-9]+)?/(?:@|%40)me/?", re.IGNORECASE)
    _INVITES = re.compile("/invites", re.IGNORECASE)

    def is_plain(self) -> bool:
        return self._HASH_REACTION.fullmatch(self.raw) is not None or self._first_oddity() is None

    def loggable(self) -> str:
        """Cut before whatever isn't plain, and before an invite code."""
        ends = [len(self.raw)]
        oddity = self._first_oddity()
        if oddity is not None:
            ends.append(oddity)

        invites = self._INVITES.search(self.raw)
        if invites is not None:
            ends.append(invites.end())
        return self.raw[:min(ends)] + "…"

    def _first_oddity(self) -> int | None:
        """Where the path stops being plain."""
        found = [match.start() for match in self._ESCAPE.finditer(self.raw) if self._changes_the_path(match[0])]
        misplaced = self._MISPLACED.search(self.raw)
        if misplaced is not None:
            found.append(misplaced.start())

        if not found and not self._is_text():
            found.append(self.raw.index("%"))
        return min(found, default=None)

    @classmethod
    def _changes_the_path(cls, escape: str) -> bool:
        char = unquote(escape)
        return char in cls._MEANINGFUL or not char.isprintable()

    def _is_text(self) -> bool:
        """False for bytes no text has, an overlong "/" among them."""
        try:
            unquote_to_bytes(self.raw).decode()
        except UnicodeDecodeError:
            return False
        return True
