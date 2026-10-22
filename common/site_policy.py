#!/usr/bin/env python3
"""Is a site blocked for a device right now by the household's own rules
(internal #174, the internal design notes "The site check")?

The DNS rules controller/adguard_sync.py writes are computed for every
device at once and handed to AdGuard. This answers the same question for
one device and one host name, from the same tables and with the same
helpers (matching.device_domain_reason(), category_applies_to_device(),
schedule_eval.schedule_is_active_for_device()), so the Kids Dashboard's
checker and the Watch page's "YouTube is blocked right now" agree with
what is enforced. tests/test_site_policy.py runs the rule builders and
this class over the same data and compares the answers.

It reads only OptiGate's own tables. It never resolves or fetches the
name. What it does not know: AdGuard's own filter lists, and what an
integration decides (yt_policy, the Crunchyroll show rules).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

import matching
import schedule_eval

KIND_DOMAIN = "domain"
KIND_CATEGORY = "category"
KIND_SCHEDULE = "schedule"


@dataclass(frozen=True)
class Block:
    """Why a host is blocked: a managed domain the device isn't given
    (`domain`, no name), a category assigned to it (`category`, its
    name), or a category a schedule blocks while it is active
    (`schedule`, the schedule's name; `category` names what it blocks)."""

    kind: str
    name: str = ""
    category: str = ""
    schedule_id: int | None = None


class SitePolicy:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def block(self, device: sqlite3.Row, host: str, now: datetime | None = None) -> Block | None:
        """The first rule that blocks `host` for `device` at `now`, or
        None. A device with no id (an orphaned binding) has no rules."""
        if device is None or device["id"] is None:
            return None

        now = now or datetime.now(timezone.utc)
        domain = matching.find_domain(self._conn, host)

        if domain is not None and self._denied_by_its_domain(device, domain):
            return Block(KIND_DOMAIN)

        for match in matching.find_categories_for_hostname(self._conn, host):
            if match["overridden"] or self._excepted(device, match["pattern"]):
                continue

            found = self._category_block(device, match["category"], now)

            if found is not None:
                return found

        return None

    def _denied_by_its_domain(self, device: sqlite3.Row, domain: sqlite3.Row) -> bool:
        # A trusted domain has no deny rule at any tier.
        if domain["mode"] == "trusted":
            return False

        return matching.device_domain_reason(self._conn, device, domain) is None

    def _excepted(self, device: sqlite3.Row, pattern: str) -> bool:
        """Whether a category's deny for this exact pattern leaves the
        device out, as build_category_deny_rules() decides it: by the
        domain's own grants when the pattern is also a managed domain,
        else by a Global Always Allow entry for it."""
        wanted = matching.normalize_domain_pattern(pattern)

        for row in self._conn.execute("SELECT * FROM domains ORDER BY id DESC"):
            if matching.normalize_domain_pattern(row["pattern"]) == wanted:
                return matching.device_domain_reason(self._conn, device, row) is not None

        for row in self._conn.execute("SELECT * FROM adguard_allowlist"):
            if matching.normalize_domain_pattern(row["pattern"]) == wanted:
                return matching.device_allowlist_reason(self._conn, device, row) is not None

        return False

    def _category_block(self, device: sqlite3.Row, category: sqlite3.Row, now: datetime) -> Block | None:
        if matching.category_applies_to_device(self._conn, device, category):
            return Block(KIND_CATEGORY, category["name"], category["name"])

        schedules = self._conn.execute(
            "SELECT s.* FROM schedule_categories sc JOIN schedules s ON s.id = sc.schedule_id "
            "WHERE sc.category_id = ? AND s.lockout_all = 0 ORDER BY s.id",
            (category["id"],),
        ).fetchall()

        for schedule in schedules:
            active = schedule_eval.schedule_is_active_for_device(self._conn, schedule, device, now)

            if active and matching.schedule_applies_to_device(self._conn, device, schedule):
                return Block(KIND_SCHEDULE, schedule["name"], category["name"], schedule["id"])

        return None
