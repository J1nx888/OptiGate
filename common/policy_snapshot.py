#!/usr/bin/env python3
"""The household's policy configuration, read once and reused until an edit
(internal #184, the internal database review Phase 3).

A PolicySnapshot holds the small configuration tables a decision reads
(managed domains and their paths, every grant, Always Allow, category and
schedule assignments, two settings) and answers the same questions as
common/matching.py's per-row queries, without a query. PolicyCache keeps
one snapshot and rebuilds it only when config_generation changes: triggers
bump it on every write to those tables (db.GENERATION_TABLES), so an edit
still applies on the next connection.

Identity is never in a snapshot: device_bindings change all the time, so
resolve_device() stays a per-request query.
"""
from __future__ import annotations

import sqlite3
import threading
from typing import Iterable

import db
import matching
from own_rule import OwnRule

# A label wildcard more than this many times in one pattern is matched under
# the regex guard: each extra one multiplies the backtracking a host can force.
_UNGUARDED_WILDCARDS = 1


class GrantSets:
    """One kind of grant (domains, Always Allow, categories, schedules) as
    (subject id, object id) pairs per axis: user, group, device."""

    def __init__(self, users: Iterable[tuple[int, int]], groups: Iterable[tuple[int, int]],
                 devices: Iterable[tuple[int, int]]) -> None:
        self._users = frozenset(users)
        self._groups = frozenset(groups)
        self._devices = frozenset(devices)

    @classmethod
    def load(cls, conn: sqlite3.Connection, object_column: str, user_table: str, group_table: str,
             device_table: str) -> GrantSets:
        def pairs(table: str, subject_column: str) -> list[tuple[int, int]]:
            return [
                (row[0], row[1])
                for row in conn.execute(f"SELECT {subject_column}, {object_column} FROM {table}")
            ]

        return cls(pairs(user_table, "user_id"), pairs(group_table, "group_id"), pairs(device_table, "device_id"))

    def axis(self, device: sqlite3.Row, object_id: int) -> str | None:
        """'user', 'group' or 'device': the first axis granting `object_id`
        to `device`, in matching.device_domain_reason()'s order."""
        if device["user_id"] is not None and (device["user_id"], object_id) in self._users:
            return "user"

        if device["group_id"] is not None and (device["group_id"], object_id) in self._groups:
            return "group"

        if (device["id"], object_id) in self._devices:
            return "device"

        return None


class DomainMatcher:
    """matching.find_domain() over rows already read: the lowest id whose
    pattern matches. A plain domain is a dictionary lookup of the host's
    suffixes, a pattern with one label wildcard is matched in-process, and
    only the rest pay for the regex guard."""

    def __init__(self, rows: Iterable[sqlite3.Row]) -> None:
        literal: dict[str, sqlite3.Row] = {}
        unguarded = []
        guarded = []

        for row in sorted(rows, key=lambda row: row["id"]):
            pattern = row["pattern"]
            rx = matching._domain_regex(pattern)

            if rx is None:
                continue

            if matching.is_literal_pattern(pattern):
                literal.setdefault(pattern.replace("\\", "").lower(), row)
            elif self._few_wildcards(pattern):
                unguarded.append((row, rx))
            else:
                guarded.append((row, rx))

        self._literal = literal
        self._unguarded = tuple(unguarded)
        self._guarded = tuple(guarded)

    @staticmethod
    def _few_wildcards(pattern: str) -> bool:
        wildcard = matching.pattern_to_wildcard(pattern)
        return wildcard is not None and wildcard.count("*") <= _UNGUARDED_WILDCARDS

    def find(self, hostname: str) -> sqlite3.Row | None:
        host = (hostname or "").strip().rstrip(".").lower()
        if not host:
            return None

        labels = host.split(".")
        best = None

        for start in range(len(labels)):
            row = self._literal.get(".".join(labels[start:]))
            if row is not None and (best is None or row["id"] < best["id"]):
                best = row

        best = self._first_below(self._unguarded, best, lambda row, rx: rx.search(host) is not None)
        return self._first_below(
            self._guarded, best,
            lambda row, rx: matching._search_with_timeout(rx, host, when_slow=matching.restricts_when_slow(row)),
        )

    @staticmethod
    def _first_below(candidates, best: sqlite3.Row | None, matches) -> sqlite3.Row | None:
        for row, rx in candidates:
            if best is not None and row["id"] > best["id"]:
                break
            if matches(row, rx):
                return row

        return best


class PolicySnapshot:
    """An immutable copy of the policy configuration; see the module docstring."""

    def __init__(
        self, domains: Iterable[sqlite3.Row], domain_paths: Iterable[tuple[int, str]], domain_grants: GrantSets,
        allowlist: Iterable[sqlite3.Row], allowlist_grants: GrantSets, category_grants: GrantSets,
        schedule_grants: GrantSets, category_schedules: Iterable[tuple[int, sqlite3.Row]], settings: dict[str, str],
    ) -> None:
        unknown = set(settings) - set(db.GENERATION_SETTINGS)
        if unknown:
            raise ValueError(f"settings outside the snapshot: {sorted(unknown)}")

        self._domains = tuple(sorted(domains, key=lambda row: row["id"]))
        self._matcher = DomainMatcher(self._domains)
        self._own_rules = {
            row["id"]: OwnRule.from_json(row["own_rule"]) for row in self._domains if row["own_rule"] is not None
        }
        self._domain_grants = domain_grants
        self._allowlist = tuple(sorted(allowlist, key=lambda row: row["id"]))
        self._allowlist_grants = allowlist_grants
        self._category_grants = category_grants
        self._schedule_grants = schedule_grants
        self._settings = dict(settings)

        paths: dict[int, list[str]] = {}
        for domain_id, pattern in domain_paths:
            paths.setdefault(domain_id, []).append(pattern)
        self._paths = {domain_id: tuple(patterns) for domain_id, patterns in paths.items()}

        schedules: dict[int, list[sqlite3.Row]] = {}
        for category_id, schedule in category_schedules:
            schedules.setdefault(category_id, []).append(schedule)
        self._category_schedules = {
            category_id: tuple(sorted(rows, key=lambda row: row["id"])) for category_id, rows in schedules.items()
        }

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> PolicySnapshot:
        settings = {
            row["key"]: row["value"]
            for row in conn.execute(
                f"SELECT key, value FROM settings WHERE key IN ({','.join('?' * len(db.GENERATION_SETTINGS))})",
                db.GENERATION_SETTINGS,
            )
        }
        category_schedules = [
            (row["category_id"], row)
            for row in conn.execute(
                "SELECT sc.category_id, s.* FROM schedule_categories sc JOIN schedules s ON s.id = sc.schedule_id "
                "WHERE s.lockout_all = 0"
            )
        ]
        return cls(
            domains=conn.execute("SELECT * FROM domains").fetchall(),
            domain_paths=[(row["domain_id"], row["pattern"]) for row in conn.execute(
                "SELECT domain_id, pattern FROM domain_paths ORDER BY id")],
            domain_grants=GrantSets.load(conn, "domain_id", "user_domains", "group_domains", "device_domains"),
            allowlist=conn.execute("SELECT * FROM adguard_allowlist").fetchall(),
            allowlist_grants=GrantSets.load(
                conn, "allowlist_id", "user_adguard_allowlist", "group_adguard_allowlist", "device_adguard_allowlist",
            ),
            category_grants=GrantSets.load(conn, "category_id", "category_users", "category_groups", "category_devices"),
            schedule_grants=GrantSets.load(conn, "schedule_id", "schedule_users", "schedule_groups", "schedule_devices"),
            category_schedules=category_schedules,
            settings=settings,
        )

    def find_domain(self, hostname: str) -> sqlite3.Row | None:
        return self._matcher.find(hostname)

    def domains(self, mode: str | None = None) -> tuple[sqlite3.Row, ...]:
        """Every managed domain in id order, or only those of one mode."""
        if mode is None:
            return self._domains
        return tuple(row for row in self._domains if row["mode"] == mode)

    def domain_reason(self, device: sqlite3.Row, domain: sqlite3.Row) -> str | None:
        """matching.device_domain_reason()."""
        if domain["is_global"]:
            return "global_domain"

        return self._assigned(device, domain)

    def _assigned(self, device: sqlite3.Row, domain: sqlite3.Row) -> str | None:
        axis = self._domain_grants.axis(device, domain["id"])
        return None if axis is None else f"{axis}_domain"

    def own_rule(self, domain: sqlite3.Row) -> OwnRule | None:
        """The parent's rule an integration set aside when it took this site (common/site_grants.py)."""
        return self._own_rules.get(domain["id"])

    def own_reason(self, device: sqlite3.Row, domain: sqlite3.Row) -> str | None:
        """domain_reason() by the set-aside rule, which must exist: the site's assignments are the parent's."""
        if self._own_rules[domain["id"]].opens_for_everyone:
            return "global_domain"

        return self._assigned(device, domain)

    def domain_for_pattern(self, pattern: str) -> sqlite3.Row | None:
        """The newest managed domain spelling `pattern` the same way, ignoring backslashes."""
        wanted = matching.normalize_domain_pattern(pattern)

        for row in reversed(self._domains):
            if matching.normalize_domain_pattern(row["pattern"]) == wanted:
                return row

        return None

    def has_path_rules(self, domain_id: int) -> bool:
        return domain_id in self._paths

    def path_allowed(self, domain_id: int, path: str) -> bool:
        """matching.path_allowed()."""
        return self.path_matches(self._paths.get(domain_id, ()), path)

    @staticmethod
    def path_matches(patterns: Iterable[str], path: str) -> bool:
        path = path or "/"

        for pattern in patterns:
            rx = matching._path_regex(pattern)
            if rx is not None and matching._search_with_timeout(rx, path):
                return True

        return False

    def allowlist(self) -> tuple[sqlite3.Row, ...]:
        """Every Always Allow entry in id order."""
        return self._allowlist

    def allowlist_reason(self, device: sqlite3.Row, entry: sqlite3.Row) -> str | None:
        """matching.device_allowlist_reason()."""
        if entry["is_global"]:
            return "global_allowlist"

        axis = self._allowlist_grants.axis(device, entry["id"])
        return None if axis is None else f"{axis}_allowlist"

    def allowlist_for_pattern(self, pattern: str) -> sqlite3.Row | None:
        """The oldest Always Allow entry spelling `pattern` the same way, ignoring backslashes."""
        wanted = matching.normalize_domain_pattern(pattern)

        for row in self._allowlist:
            if matching.normalize_domain_pattern(row["pattern"]) == wanted:
                return row

        return None

    def category_applies(self, device: sqlite3.Row, category: sqlite3.Row) -> bool:
        """matching.category_applies_to_device()."""
        return bool(category["is_global"]) or self._category_grants.axis(device, category["id"]) is not None

    def schedule_applies(self, device: sqlite3.Row, schedule: sqlite3.Row) -> bool:
        """matching.schedule_applies_to_device()."""
        return bool(schedule["is_global"]) or self._schedule_grants.axis(device, schedule["id"]) is not None

    def category_schedules(self, category_id: int) -> tuple[sqlite3.Row, ...]:
        """The non-lockout schedules that block `category_id` while active, in id order."""
        return self._category_schedules.get(category_id, ())

    def in_local_network(self, ip: str) -> bool:
        """matching.ip_in_configured_lan() without the tunnel range."""
        return matching.ip_in_local_network(self._settings.get("local_network"), ip)

    def setting(self, key: str, default: str | None = None) -> str | None:
        if key not in db.GENERATION_SETTINGS:
            raise KeyError(f"{key!r} is not in the policy snapshot")
        return self._settings.get(key, default)


class PolicyCache:
    """One process's current PolicySnapshot. A call costs one primary-key
    read while nothing was edited. Safe across threads: a snapshot is
    never changed, only replaced."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: tuple[str, int] | None = None
        self._snapshot: PolicySnapshot | None = None

    def get(self, conn: sqlite3.Connection) -> PolicySnapshot:
        # Inside a transaction the connection may see its own uncommitted
        # edit, which another connection must never be handed.
        if conn.in_transaction:
            return PolicySnapshot.load(conn)

        cached = self._cached(self._key_of(conn))
        if cached is not None:
            return cached

        conn.execute("BEGIN")
        try:
            key = self._key_of(conn)
            snapshot = PolicySnapshot.load(conn)
        finally:
            conn.execute("COMMIT")

        if key is not None:
            with self._lock:
                self._key, self._snapshot = key, snapshot

        return snapshot

    def _cached(self, key: tuple[str, int] | None) -> PolicySnapshot | None:
        with self._lock:
            if key is not None and key == self._key:
                return self._snapshot
        return None

    @staticmethod
    def _key_of(conn: sqlite3.Connection) -> tuple[str, int] | None:
        """None for a database without the counter yet: then nothing is cached."""
        try:
            row = conn.execute("SELECT token, generation FROM config_generation WHERE singleton_id = 1").fetchone()
        except sqlite3.OperationalError:
            return None
        return None if row is None else (row[0], row[1])


# The one cache a process shares (the dashboard's request threads, a helper's loop).
SHARED = PolicyCache()
