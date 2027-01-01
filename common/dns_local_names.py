#!/usr/bin/env python3
"""Local DNS names (table dns_local_names; docs/features/dns-filtering.md, "Local names"): names OptiGate's
DNS server answers itself for devices, such as a printer or a NAS.

LocalName is one checked row. The dashboard builds one before it saves (dashboard/services/local_names.py
turns a refusal into a message code). The controller builds one for every row when it compiles policy.json
(controller/dns_policy.py) and leaves out a row that fails, so a row in another shape can't make the plugin
refuse the whole policy. Stdlib only: common/ is also copied into the proxy image.
"""
from __future__ import annotations

import ipaddress
import re

WILDCARD_PREFIX = "*."

# Two or more labels of lower-case letters, digits and hyphens, at most 253 characters, no trailing dot.
# The last label has a letter, so a dotted number (192.168.001.050) is never a host.
_HOST = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?=[a-z0-9-]*[a-z])[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
)


class LocalName:
    """One local name: an exact host, or "*." + host for every name below that host (not the host itself),
    answered with an IPv4 address (an A record) or another host (a CNAME)."""

    def __init__(self, name: str, answer: str) -> None:
        if not self.is_name(name):
            raise ValueError(f"{name!r} isn't a host name or *.<host name>")
        if not (self.is_address(answer) or self.is_host(answer)):
            raise ValueError(f"{answer!r} isn't an IPv4 address or a host name")

        self._name = name
        self._answer = answer

    @staticmethod
    def is_host(text: str) -> bool:
        return _HOST.fullmatch(text) is not None

    @classmethod
    def is_name(cls, text: str) -> bool:
        return cls.is_host(text.removeprefix(WILDCARD_PREFIX))

    @staticmethod
    def is_address(text: str) -> bool:
        try:
            ipaddress.IPv4Address(text)
        except ValueError:
            return False
        return True

    @property
    def name(self) -> str:
        return self._name

    @property
    def answer(self) -> str:
        return self._answer

    def is_self_alias(self) -> bool:
        """An alias to its own name or, for a wildcard, to a name the wildcard covers: a loop."""
        if self._name.startswith(WILDCARD_PREFIX):
            return self._answer.endswith("." + self._name.removeprefix(WILDCARD_PREFIX))
        return self._answer == self._name

    def to_policy(self) -> dict[str, str]:
        """policy.json's local_names entry: {"name", "a"} for an address, {"name", "cname"} for a host."""
        return {"name": self._name, "a" if self.is_address(self._answer) else "cname": self._answer}
