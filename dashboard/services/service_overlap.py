"""Which other categories also block a blocked service's domains (docs/features/blocked-services.md): the
Services card's and the Blocked service card's "Also blocked by". Turning a service off doesn't unblock a domain
another category still blocks, and the starter categories (Facebook, TikTok, ...) overlap the service list's
apps, so the card names them."""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence

import matching
from integration_categories import entry_host

# Patterns per query: well under SQLite's variable limit.
_SQL_BATCH = 500


class ServiceOverlap:
    """For each service, the categories other than its own that block someone and list one of its plain domains
    or a parent of one, with how many of its domains each covers. A category that blocks nobody (not for
    Everyone, no person, group or device, in no schedule) is left out: it blocks none of them."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def covering(self, entries: Mapping[str, Sequence[str]], own: Mapping[str, int]) -> dict[str, list[dict]]:
        """`entries`: each service's category entries; `own`: each service's own category id, if it has one.
        Answers each service's covering categories, most domains first, then by name."""
        hosts_by_pattern: dict[str, set[tuple[str, str]]] = {}
        for service_id, patterns in entries.items():
            for pattern in patterns:
                host = entry_host(pattern)
                if host is None:
                    continue  # a wildcard entry: only a plain domain is looked up
                for spelling in matching.stored_suffix_spellings(host):
                    hosts_by_pattern.setdefault(spelling, set()).add((service_id, host))

        covered: dict[str, dict[int, set[str]]] = {}
        blocking = self._blocking()
        for row in self._rows(list(hosts_by_pattern)):
            if row["category_id"] not in blocking:
                continue
            for service_id, host in hosts_by_pattern[row["pattern"]]:
                if own.get(service_id) != row["category_id"]:
                    covered.setdefault(service_id, {}).setdefault(row["category_id"], set()).add(host)

        return {
            service_id: sorted(
                ({"id": category_id, "name": blocking[category_id], "count": len(hosts)}
                 for category_id, hosts in by_category.items()),
                key=lambda item: (-item["count"], item["name"].casefold()),
            )
            for service_id, by_category in covered.items()
        }

    def _rows(self, patterns: list[str]) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for start in range(0, len(patterns), _SQL_BATCH):
            batch = patterns[start:start + _SQL_BATCH]
            rows += self._conn.execute(
                f"SELECT DISTINCT category_id, pattern FROM category_domains WHERE pattern IN ({','.join('?' * len(batch))})",
                batch,
            ).fetchall()
        return rows

    def _blocking(self) -> dict[int, str]:
        """The categories that block someone, by id, with their names."""
        return {row["id"]: row["name"] for row in self._conn.execute(
            "SELECT id, name FROM categories c WHERE c.is_global = 1"
            " OR EXISTS (SELECT 1 FROM category_users t WHERE t.category_id = c.id)"
            " OR EXISTS (SELECT 1 FROM category_groups t WHERE t.category_id = c.id)"
            " OR EXISTS (SELECT 1 FROM category_devices t WHERE t.category_id = c.id)"
            " OR EXISTS (SELECT 1 FROM schedule_categories t WHERE t.category_id = c.id)"
        )}
