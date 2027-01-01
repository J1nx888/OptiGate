"""The regular expressions OptiGate takes as a site pattern: only what every program that runs one reads alike."""
from __future__ import annotations

import re

import matching


class PortableRegex:
    """A hand-written site pattern, checked for Python (Squid's helpers), PCRE2 (sni-router's HAProxy) and
    .NET's linear-time engine (the OptiGate DNS App). HAProxy refuses its whole list over one pattern it
    can't read, and the DNS App skips the rule, which opens the site (internal #823).

    It is a list of what is allowed, not of what isn't: the engines differ in too many ways, some of them
    silent (`{,3}` is a count in Python and plain text in the others)."""

    # Longer than any form stores; well within one line of HAProxy's list and admin commands.
    _MAX_LENGTH = 4096

    _ESCAPE = r"\\[.dw-]"
    # A hyphen only first or last: between a type like \d and a character PCRE2 refuses it.
    _SET = rf"\[\^?-?(?:[A-Za-z0-9_.](?:-[A-Za-z0-9_.])?|{_ESCAPE})+-?\]"
    _ONE = rf"(?:[A-Za-z0-9_.-]|{_ESCAPE}|{_SET})"
    # Two digits cover a name's longest label (63).
    _COUNT = r"\{\d{1,2}(?:,\d{0,2})?\}"
    # A group may be optional, never repeated: on a long name `(a*)*b` runs Python and PCRE2 into their limits,
    # and PCRE2 writes a counted group out in full. A pattern matches every subdomain anyway.
    _PIECE = rf"{_ONE}(?:(?:[*+?]|{_COUNT})\??)?|\)\??|\((?:\?:)?|[|^$]"
    _PATTERN = re.compile(rf"(?:{_PIECE})+")

    def __init__(self, pattern: str) -> None:
        self._pattern = pattern

    def compiles(self) -> None:
        """Raises re.error for a pattern that isn't a regular expression, on its own (`a)|(b` closes the anchoring
        around it, and matches far more) or in the form every program uses it."""
        re.compile(self._pattern)
        re.compile(matching.domain_suffix_regex_body(self._pattern))

    def is_portable(self) -> bool:
        if len(self._pattern) > self._MAX_LENGTH or not self._PATTERN.fullmatch(self._pattern):
            return False

        try:
            self.compiles()
        except re.error:
            return False

        return True
