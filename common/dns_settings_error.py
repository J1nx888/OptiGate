#!/usr/bin/env python3
"""The base of the DNS settings' validation errors."""
from __future__ import annotations


class DnsSettingsError(ValueError):
    """An invalid DNS setting. `code` is the server message code the dashboard
    returns with it, `params` the values its text names, and `field` what it
    belongs to: the request field the SPA marks, or for the resolver the setting."""

    def __init__(self, code: str, text: str, *, params: dict[str, str] | None = None,
                 field: str | None = None) -> None:
        super().__init__(text)
        self.code = code
        self.text = text
        self.params = dict(params or {})
        self.field = field
