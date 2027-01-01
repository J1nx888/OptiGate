#!/usr/bin/env python3
"""DNS protections for the OptiGate DNS App (docs/features/dns-filtering.md,
"Protections"): AAAA filtering for filtered devices, and DNS rebinding
protection with the admin's exceptions. The dashboard validates and saves
them (Settings > Filtering > DNS protections); the controller copies them
into policy.json's "protections", and the plugin applies them to resolved
answers.

Stdlib only: common/ is also copied into the proxy image.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable

import db
import dns_layout
from dns_settings_error import DnsSettingsError

AAAA_FILTER_SETTING = "dns_aaaa_filter"
REBINDING_SETTING = "dns_rebinding_protection"
REBINDING_ALLOWED_SETTING = "dns_rebinding_allowed"

MAX_REBINDING_ALLOWED = 50

# policy.json's name grammar (controller/dns_rules.py Match): lower-case
# labels of 1-63 characters, no wildcard, no trailing dot. One label is
# enough, so a private top-level name a router answers (lan) can be listed.
_NAME = re.compile(r"[a-z0-9_-]{1,63}(?:\.[a-z0-9_-]{1,63})*")
# How much of a refused line the message repeats: enough for any real name.
_MAX_SHOWN = 300


class ProtectionSettingsError(DnsSettingsError):
    """An invalid exception list."""


class ProtectionSettings:
    """The DNS protections, always valid: the exceptions are lower case,
    unique, sorted (Python string order, like policy.json's other lists)
    and at most MAX_REBINDING_ALLOWED. Both switches are on unless an admin
    turned them off."""

    def __init__(self, aaaa_filter: bool, rebinding: bool, rebinding_allowed: Iterable[str]) -> None:
        names = sorted({self._canonical(value) for value in rebinding_allowed if value.strip()})
        if len(names) > MAX_REBINDING_ALLOWED:
            raise ProtectionSettingsError(
                "settings.protections.too_many_names",
                f"At most {MAX_REBINDING_ALLOWED} exceptions. Remove some, or list a shorter name that covers several.",
                params={"max": str(MAX_REBINDING_ALLOWED)}, field="rebinding_allowed",
            )

        self._aaaa_filter = bool(aaaa_filter)
        self._rebinding = bool(rebinding)
        self._rebinding_allowed = tuple(names)

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> ProtectionSettings:
        """The stored protections. Only a stored "0" turns a switch off, and
        an unreadable exception list is empty, so a damaged row never
        weakens a protection."""
        aaaa_filter = db.get_setting(conn, AAAA_FILTER_SETTING) != "0"
        rebinding = db.get_setting(conn, REBINDING_SETTING) != "0"

        try:
            return cls(aaaa_filter, rebinding, cls._stored_names(db.get_setting(conn, REBINDING_ALLOWED_SETTING)))
        except ProtectionSettingsError:
            return cls(aaaa_filter, rebinding, ())

    def save(self, conn: sqlite3.Connection) -> None:
        """Writes the three settings rows; the caller commits."""
        db.set_setting(conn, AAAA_FILTER_SETTING, "1" if self._aaaa_filter else "0")
        db.set_setting(conn, REBINDING_SETTING, "1" if self._rebinding else "0")
        db.set_setting(conn, REBINDING_ALLOWED_SETTING, json.dumps(list(self._rebinding_allowed)))

    @property
    def aaaa_filter(self) -> bool:
        return self._aaaa_filter

    @property
    def rebinding(self) -> bool:
        return self._rebinding

    @property
    def rebinding_allowed(self) -> tuple[str, ...]:
        return self._rebinding_allowed

    def to_json(self) -> dict:
        """policy.json's "protections" block; the Settings view shows the same."""
        return {
            "aaaa_filter": self._aaaa_filter,
            "rebinding": self._rebinding,
            "rebinding_allowed": list(self._rebinding_allowed),
        }

    @staticmethod
    def _canonical(value: str) -> str:
        """Lower case without the root dot. Anything that isn't a plain DNS
        name (a wildcard, a URL, an empty label) is refused."""
        shown = value.strip()
        name = shown.lower().removesuffix(".")
        if len(shown) > _MAX_SHOWN:
            shown = shown[:_MAX_SHOWN] + "…"

        if len(name) > dns_layout.MAX_NAME_LENGTH or not _NAME.fullmatch(name):
            raise ProtectionSettingsError(
                "settings.protections.bad_suffix",
                f"{shown} isn't a domain name. Enter names like plex.direct, one per line, without * or http://.",
                params={"value": shown}, field="rebinding_allowed",
            )
        return name

    @staticmethod
    def _stored_names(raw: str | None) -> list[str]:
        """The stored list; anything but a JSON list of text reads as none."""
        try:
            value = json.loads(raw) if raw else []
        except (ValueError, RecursionError):
            return []

        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            return []
        return value
