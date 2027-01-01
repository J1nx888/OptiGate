#!/usr/bin/env python3
"""A release number, X.Y.Z, ordered numerically: Technitium's releases
(common/dns_versions.py) and OptiGate's own (internal #749). Stdlib only and
nothing else from common/, because the host's upgrade program
(upgrade/optigate_upgrade.py) runs it outside every image."""
from __future__ import annotations

import re
from dataclasses import dataclass

_VERSION = re.compile(r"(\d{1,4})\.(\d{1,4})\.(\d{1,6})")
_TAG_PREFIX = "v"


@dataclass(frozen=True, order=True)
class Version:
    """A release number, X.Y.Z, ordered numerically."""

    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, text: object) -> Version | None:
        if not isinstance(text, str):
            return None
        match = _VERSION.fullmatch(text)
        if match is None:
            return None
        return cls(*(int(part) for part in match.groups()))

    @classmethod
    def from_tag(cls, tag: object) -> Version | None:
        """OptiGate's release tags are v2.0.0."""
        if not isinstance(tag, str) or not tag.startswith(_TAG_PREFIX):
            return None
        return cls.parse(tag[len(_TAG_PREFIX):])

    def tag(self) -> str:
        return f"{_TAG_PREFIX}{self}"

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"
