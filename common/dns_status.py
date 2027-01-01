#!/usr/bin/env python3
"""How OptiGate judges its DNS server (docs/server/technitium.md, "Health
and statistics"): Technitium answering, the OptiGate DNS App's status.json
fresh, and the policy the controller last wrote in force. The controller's dns_server
events (controller/technitium_sync.py) and the dashboard's Health card
(dashboard/services/dns_health.py) both use it, so they can't disagree.

Stdlib only: common/ is also copied into the proxy image (Python 3.11).
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import db
import dns_layout
from technitium_client import TechnitiumClient, TechnitiumError

# The controller sets dns_policy_version right after it replaces policy.json,
# and the plugin reloads within a second; a minute also covers loading big
# category sets, without hiding a plugin that never applies the file.
POLICY_GRACE_SECONDS = 60

# How old status.json is (DnsServerCheck.freshness()).
FRESH = "fresh"
STALE = "stale"
MISSING = "missing"

# What keeps devices from being filtered as the controller intends, worst
# first (DnsServerCheck.problem()).
UNREACHABLE = "unreachable"
STATUS_MISSING = "status_missing"
STATUS_STALE = "status_stale"
POLICY_ERROR = "policy_error"
NO_POLICY = "no_policy"
POLICY_PENDING = "policy_pending"
POLICY_PROBLEMS = (NO_POLICY, POLICY_PENDING)

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def answers(client: TechnitiumClient) -> bool:
    """Whether Technitium answers its API health check (no token needed
    from loopback); any failure counts as not answering."""
    try:
        client.health_check()
    except TechnitiumError:
        return False
    return True


def is_count(value: object) -> bool:
    """A non-negative int that isn't a bool: how status.json and
    Technitium's statistics give counts."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


class PluginStatus:
    """status.json as the plugin last wrote it (docs/backend/dns-plugin.md,
    "Files on /config/dns"): a schema-1 object with a valid `at`. A field of
    the wrong type reads as absent."""

    def __init__(self, fields: dict) -> None:
        if fields.get("schema") != 1:
            raise ValueError("status.json is not schema 1")
        at = fields.get("at")
        try:
            self._at = datetime.strptime(at, TIME_FORMAT).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"status.json has no valid at: {at!r}") from exc
        self._fields = dict(fields)

    @classmethod
    def read(cls, directory: str) -> PluginStatus | None:
        """None when the file is missing or isn't a status. The plugin
        writes it whole (temp file and rename), so a read never sees half."""
        try:
            with open(os.path.join(directory, dns_layout.STATUS_FILE), encoding="utf-8") as file:
                fields = json.load(file)
        except (OSError, ValueError):
            return None
        if not isinstance(fields, dict):
            return None

        try:
            return cls(fields)
        except ValueError:
            return None

    @property
    def at(self) -> datetime:
        return self._at

    def fresh(self, now: datetime) -> bool:
        return now - self._at <= timedelta(seconds=dns_layout.STATUS_MAX_AGE_SECONDS)

    @property
    def started_at(self) -> str | None:
        return self._text("started_at")

    @property
    def plugin_version(self) -> str | None:
        return self._text("plugin_version")

    @property
    def policy_version(self) -> str | None:
        return self._text("policy_version")

    @property
    def policy_error(self) -> str | None:
        return self._text("policy_error")

    @property
    def counters(self) -> dict[str, int]:
        counters = self._fields.get("counters")
        if not isinstance(counters, dict):
            return {}
        return {name: value for name, value in counters.items() if is_count(value)}

    @property
    def skipped_regex(self) -> list[str]:
        skipped = self._fields.get("skipped_regex")
        if not isinstance(skipped, list):
            return []
        return [item for item in skipped if isinstance(item, str)]

    @property
    def events_dropped(self) -> int:
        value = self._fields.get("events_dropped")
        return value if is_count(value) else 0

    def _text(self, key: str) -> str | None:
        value = self._fields.get(key)
        return value if isinstance(value, str) and value else None


class DnsServerCheck:
    """One look at the DNS server. `reachable`: whether Technitium answered
    its health check (None: not asked). `written_version`: the
    dns_policy_version setting. `written_at`: when the controller wrote
    that policy, from policy.json's modification time (the setting has no
    time of its own; the controller sets it right after replacing the
    file, which it rewrites only when the version changes)."""

    def __init__(
        self,
        reachable: bool | None,
        status: PluginStatus | None,
        written_version: str | None,
        written_at: datetime | None,
        now: datetime,
    ) -> None:
        if now.tzinfo is None:
            raise ValueError("now must carry a time zone")
        self._reachable = reachable
        self._status = status
        self._written_version = written_version
        self._written_at = written_at
        self._now = now

    @classmethod
    def load(
        cls, conn: sqlite3.Connection, directory: str, reachable: bool | None, now: datetime | None = None,
    ) -> DnsServerCheck:
        return cls(
            reachable,
            PluginStatus.read(directory),
            db.get_setting(conn, dns_layout.POLICY_VERSION_SETTING),
            cls._modified(os.path.join(directory, dns_layout.POLICY_FILE)),
            now or datetime.now(timezone.utc),
        )

    @property
    def reachable(self) -> bool | None:
        return self._reachable

    @property
    def status(self) -> PluginStatus | None:
        return self._status

    def freshness(self) -> str:
        if self._status is None:
            return MISSING
        return FRESH if self._status.fresh(self._now) else STALE

    def policy_applied(self) -> bool | None:
        """Whether the plugin enforces the policy the controller last wrote;
        None when either side is unknown."""
        if self._written_version is None or self.freshness() != FRESH:
            return None
        return self._status.policy_version == self._written_version

    def problem(self) -> str | None:
        """The worst thing keeping devices from being filtered as the
        controller intends, or None."""
        if self._reachable is False:
            return UNREACHABLE

        freshness = self.freshness()
        if freshness == MISSING:
            return STATUS_MISSING
        if freshness == STALE:
            return STATUS_STALE

        loaded = self._status.policy_version
        if loaded is not None and loaded == self._written_version:
            return None
        if loaded is not None and self._written_version is None:
            return None  # nothing written to compare with (policy_applied() is None too)
        if self._just_written():
            return None  # the plugin reloads within a second
        if self._status.policy_error is not None and self._written_at is not None:
            return POLICY_ERROR  # a policy file is there and the plugin refused it
        return NO_POLICY if loaded is None else POLICY_PENDING

    def _just_written(self) -> bool:
        if self._written_at is None:
            return False
        return self._now - self._written_at <= timedelta(seconds=POLICY_GRACE_SECONDS)

    @staticmethod
    def _modified(path: str) -> datetime | None:
        try:
            return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
        except OSError:
            return None
