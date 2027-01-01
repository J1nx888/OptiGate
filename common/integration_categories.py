#!/usr/bin/env python3
"""Which categories block an embedded-player integration's own hosts for
the people it is switched on for (internal #152).

A broad category (Social Media, Entertainment) can carry a service's
hosts. A parent may untick it for the integration: for a device of a
switched-on person, that category then no longer blocks the service's
own hosts, so the Watch page plays, while every other category, and the
category named for the service, still do. People it isn't switched on
for are not affected, nor is anything outside the service's portion of
the category. Nothing changes until a category is unticked.

"The service's portion" is a category entry for one of the integration's
own domains (`Embed.owned_domains`) or a name under one, never an entry
that merely contains the service's name. The integration still denies
its own sites to a switched-on person (`Embed.site_hosts`), so the site
stays blocked whatever is unticked.

Three places ask here and must agree: site_policy.SitePolicy (the Watch
page's "blocked right now"), controller/dns_rules.py's CategoryRules (a
lifted device is excepted from an unticked category's entries for the
service) and its bypass for the large categories that yield to one
(CategoryScopeBypassRules).
"""
from __future__ import annotations

import json
import re
import sqlite3

import db
import integration_registry
import matching
from policy_class import bump_eligible

# A category entry that is a plain name, escaped or not; any other
# regex is never counted as a service's own entry.
_PLAIN = re.compile(r"[a-z0-9\\.\-]+")


def entry_host(pattern: str) -> str | None:
    """The host name a plain category entry names, or None for a regex."""
    text = (pattern or "").strip().lower()
    if not _PLAIN.fullmatch(text):
        return None
    return matching.normalize_domain_pattern(text)


def under(host: str, domains: tuple[str, ...]) -> bool:
    """Whether `host` is one of `domains` or a name under one."""
    return any(host == d or host.endswith("." + d) for d in domains)


class CategoryScope:
    """One integration's unticked categories and who they are lifted for."""

    def __init__(self, conn: sqlite3.Connection, entry: integration_registry.Integration) -> None:
        self._conn = conn
        self.entry = entry
        self._embed = entry.embed
        self._skipped: frozenset[int] | None = None
        self._people: frozenset[int] | None = None
        self._lifted: dict[int, bool] = {}

    @classmethod
    def for_embedded(cls, conn: sqlite3.Connection) -> list[CategoryScope]:
        """A scope for each embedded-player integration that has a
        category setting, in registry order."""
        return [
            cls(conn, entry) for entry in integration_registry.embedded()
            if entry.embed.category_skips_setting and entry.embed.owned_domains
        ]

    # ---- the setting ----

    def skipped(self) -> frozenset[int]:
        """The ids of the categories unticked for this integration."""
        if self._skipped is None:
            self._skipped = frozenset(self._read())
        return self._skipped

    def _read(self) -> list[int]:
        key = self._embed.category_skips_setting
        if not key:
            return []
        try:
            value = json.loads(db.get_setting(self._conn, key) or "[]")
        except ValueError:
            return []
        # A damaged setting unticks nothing: every category blocks.
        if not isinstance(value, list):
            return []
        return [v for v in value if isinstance(v, int) and not isinstance(v, bool)]

    def set_skipped(self, category_ids: list[int]) -> None:
        """Stores which categories are unticked, keeping only categories
        that carry the service's entries."""
        carrying = {row["id"] for row in self.categories()}
        kept = sorted({i for i in category_ids if i in carrying})
        db.set_setting(self._conn, self._embed.category_skips_setting, json.dumps(kept))
        self._skipped = frozenset(kept)

    def categories(self) -> list[sqlite3.Row]:
        """Every category with at least one of the service's entries, by
        name: the ones the admin page lists."""
        found: set[int] = set()
        for domain in self._embed.owned_domains:
            # LIKE narrows (backslashes are literal in it); owns() decides.
            for row in self._conn.execute(
                "SELECT category_id, pattern FROM category_domains WHERE pattern LIKE ? OR pattern LIKE ?",
                ("%" + domain, "%" + re.escape(domain)),
            ):
                if row["category_id"] not in found and self.owns(row["pattern"]):
                    found.add(row["category_id"])
        if not found:
            return []
        marks = ",".join("?" for _ in found)
        return self._conn.execute(
            f"SELECT * FROM categories WHERE id IN ({marks}) ORDER BY name COLLATE NOCASE", tuple(found)
        ).fetchall()

    # ---- the decision ----

    def owns(self, pattern: str) -> bool:
        """Whether a category entry is the service's own (one of its
        domains or a name under one)."""
        host = entry_host(pattern)
        return host is not None and under(host, self._embed.owned_domains)

    def lifted(self, device: sqlite3.Row) -> bool:
        """Whether unticked categories are lifted for this device: the
        integration is on, its person is switched on, and the Watch page
        can play there (the proxy can check the player)."""
        if not self.skipped() or device is None or device["id"] is None or device["user_id"] is None:
            return False
        if self._people is None:
            self._people = frozenset(integration_registry.people_switched_on(self._conn, self.entry.key))
        if device["user_id"] not in self._people:
            return False
        if not self._embed.needs_bump:
            return True
        if device["id"] not in self._lifted:
            # Callers hold different shapes of device row; read the whole one.
            row = self._conn.execute("SELECT * FROM devices WHERE id = ?", (device["id"],)).fetchone()
            self._lifted[device["id"]] = row is not None and bump_eligible(row)
        return self._lifted[device["id"]]

    def lifts(self, device: sqlite3.Row, category_id: int, pattern: str) -> bool:
        """Whether this category's entry doesn't block this device."""
        return category_id in self.skipped() and self.owns(pattern) and self.lifted(device)
