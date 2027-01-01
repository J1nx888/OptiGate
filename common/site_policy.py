#!/usr/bin/env python3
"""Is a site blocked for a device right now by the household's own rules
(internal #174, the internal design notes "The site check")?

The DNS policy controller/dns_policy.py writes is computed for every
device at once and handed to the OptiGate DNS App. This answers the same question for
one device and one host name, from the same tables and with the same
helpers (matching.device_domain_reason(), category_applies_to_device(),
schedule_eval.schedule_is_active_for_device()), so the Kids Dashboard's
checker and the Watch page's "YouTube is blocked right now" agree with
what is enforced. tests/test_site_policy.py compiles the policy and runs
this class over the same data and compares the answers.

It reads only OptiGate's own tables. It never resolves or fetches the
name. What it does not know: the household's filter lists, and what an
integration decides (yt_policy, the Crunchyroll show rules).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Iterable

import matching
import policy_snapshot
import schedule_eval
from policy_snapshot import PolicySnapshot
from site_grants import SiteGrants

if TYPE_CHECKING:
    from integration_categories import CategoryScope

KIND_DOMAIN = "domain"
KIND_CATEGORY = "category"
KIND_SCHEDULE = "schedule"


@dataclass(frozen=True)
class Block:
    """Why a host is blocked: a managed domain the device isn't given
    (`domain`, no name), a category assigned to it (`category`, its
    name), or a category a schedule blocks while it is active
    (`schedule`, the schedule's name; `category` names what it blocks).
    `category_id` is the category's own id; it says where the rule is, not
    what was decided, so two blocks are equal without it."""

    kind: str
    name: str = ""
    category: str = ""
    schedule_id: int | None = None
    category_id: int | None = field(default=None, compare=False)


class SitePolicy:
    """`policy` defaults to the process's current snapshot (common/policy_snapshot.py)."""

    def __init__(self, conn: sqlite3.Connection, policy: PolicySnapshot | None = None) -> None:
        self._conn = conn
        self._policy = policy or policy_snapshot.SHARED.get(conn)
        self._site_grants = SiteGrants(conn, self._policy)

    def block(self, device: sqlite3.Row, host: str, now: datetime | None = None,
              scope: CategoryScope | None = None) -> Block | None:
        """The first rule that blocks `host` for `device` at `now`, or
        None. A device with no id (an orphaned binding) has no rules.
        With an integration's `scope`, a category unticked for it doesn't
        block the service's own entries for a switched-on person's device
        (common/integration_categories.py)."""
        if device is None or device["id"] is None:
            return None

        now = now or datetime.now(timezone.utc)
        domain = self._policy.find_domain(host)

        if domain is not None and self._denied_by_its_domain(device, domain):
            return Block(KIND_DOMAIN)

        for match in matching.find_categories_for_hostname(self._conn, host):
            if match["overridden"] or self._excepted(device, match["pattern"]):
                continue
            if scope is not None and scope.lifts(device, match["category"]["id"], match["pattern"]):
                continue

            found = self._category_block(device, match["category"], now)

            if found is not None:
                return found

        return None

    def first_block(self, device: sqlite3.Row, hosts: Iterable[str], now: datetime | None = None,
                    scope: CategoryScope | None = None) -> Block | None:
        """The block on the first of `hosts` that is blocked for `device`
        at `now`, or None: "is this service blocked right now, and why",
        for a service reached through several host names (an integration's
        site and its embedded player's host, in the order that names the
        cause best)."""
        now = now or datetime.now(timezone.utc)

        for host in hosts:
            found = self.block(device, host, now, scope)

            if found is not None:
                return found

        return None

    def _denied_by_its_domain(self, device: sqlite3.Row, domain: sqlite3.Row) -> bool:
        # A trusted domain has no deny rule at any tier.
        if domain["mode"] == "trusted":
            return False

        return self._site_grants.reason(device, domain) is None

    def _excepted(self, device: sqlite3.Row, pattern: str) -> bool:
        """Whether a category's deny for this exact pattern leaves the
        device out, as controller/dns_rules.py CategoryExceptions decides it: by the
        parent's own rule when there is one for the site, else by a Global
        Always Allow entry for it."""
        domain = self._policy.domain_for_pattern(pattern)
        if domain is not None:
            if self._site_grants.spares(device, domain):
                return True
            if self._site_grants.is_the_parents(domain):
                return False

        entry = self._policy.allowlist_for_pattern(pattern)
        if entry is not None:
            return self._policy.allowlist_reason(device, entry) is not None

        return False

    def _category_block(self, device: sqlite3.Row, category: sqlite3.Row, now: datetime) -> Block | None:
        if self._policy.category_applies(device, category):
            return Block(KIND_CATEGORY, category["name"], category["name"], category_id=category["id"])

        for schedule in self._policy.category_schedules(category["id"]):
            if not self._policy.schedule_applies(device, schedule):
                continue

            if schedule_eval.schedule_is_active_for_device(self._conn, schedule, device, now):
                return Block(KIND_SCHEDULE, schedule["name"], category["name"], schedule["id"], category["id"])

        return None
