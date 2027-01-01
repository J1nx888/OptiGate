#!/usr/bin/env python3
"""What a site's `domains` row decides for one device when an integration
uses that row (internal #823). Every tier asks here: the DNS policy, both proxy
helpers and common/site_policy.py.

The integration decides for the people it is switched on for. Everyone
else keeps the parent's own rule for the site (common/own_rule.py), or
none when there was none.

Stdlib only: copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import sqlite3

import crunchyroll_defaults
import integration_registry
from own_rule import OwnRule
from policy_snapshot import PolicySnapshot


class SiteGrants:
    def __init__(self, conn: sqlite3.Connection, policy: PolicySnapshot) -> None:
        self._conn = conn
        self._policy = policy

    def own_rule(self, device: sqlite3.Row, domain: sqlite3.Row) -> OwnRule | None:
        """The parent's own rule, when it is the one that decides for `device`."""
        rule = self._policy.own_rule(domain)

        if rule is None or self._switched_on(self._integration_of(domain), device):
            return None

        return rule

    def reason(self, device: sqlite3.Row, domain: sqlite3.Row) -> str | None:
        """Why the site opens for `device` (matching.device_domain_reason()'s words), or None."""
        rule = self.own_rule(device, domain)

        if rule is None:
            return self._policy.domain_reason(device, domain)

        return self._policy.own_reason(device, domain)

    @staticmethod
    def integration(domain: sqlite3.Row) -> integration_registry.Integration | None:
        """The integration whose own row this is, or None: a rule the
        parent made for the same site is only theirs."""
        return integration_registry.by_domain_pattern(domain["pattern"]) if domain["protected"] else None

    def integration_at(self, hostname: str, domain: sqlite3.Row) -> integration_registry.Integration | None:
        """The integration that checks a decrypted request to `hostname`,
        which matched `domain`. By the row, because its pattern also covers
        the host's subdomains; else by the host, for one that matched an
        older row of the parent's while the integration uses it."""
        owner = self.integration(domain) or integration_registry.by_decrypted_host(hostname)

        if owner is None:
            return None

        row = self._policy.domain_for_pattern(owner.decrypted.domain_pattern)
        return owner if row is not None and row["protected"] else None

    def is_the_parents(self, domain: sqlite3.Row) -> bool:
        """Whether the parent has a rule for the site, rather than only an integration."""
        return not domain["protected"] or self._policy.own_rule(domain) is not None

    def spares(self, device: sqlite3.Row, domain: sqlite3.Row) -> bool:
        """Whether a category's entry for exactly this site leaves `device`
        out: as the parent's own rule says, whatever an integration does.
        Only what Crunchyroll's player needs also opens for the people it
        is switched on for."""
        if not domain["protected"]:
            return self._policy.domain_reason(device, domain) is not None

        if self._policy.own_rule(domain) is not None and self._policy.own_reason(device, domain) is not None:
            return True

        return (
            domain["pattern"] in crunchyroll_defaults.PLAYER_NEEDS
            and self._switched_on(integration_registry.CRUNCHYROLL, device)
        )

    def _switched_on(self, key: str, device: sqlite3.Row) -> bool:
        return integration_registry.enabled_for_user(self._conn, key, device["user_id"])

    @staticmethod
    def _integration_of(domain: sqlite3.Row) -> str:
        owner = integration_registry.by_domain_pattern(domain["pattern"])
        return integration_registry.CRUNCHYROLL if owner is None else owner.key
