#!/usr/bin/env python3
"""The household's filter lists for the OptiGate DNS App (docs/features/filter-lists.md): every enabled
filter_lists row is fetched (or read from rules_text, for a local list), its !#include and !#if lines
applied (common/filterlist_preprocess.py), parsed with common/filterlist_parser.py and compiled into
sets/filterlist-<id>.hset and .rules on the optigate_dns volume (common/filter_lists.py), with its counts,
its skips by reason and any error on the row; its text, includes in place, is kept beside them
(.source.gz) for Check a name. A list whose compiled rules didn't change keeps its version and its files,
so neither the policy nor the plugin changes. Runs in the controller at start, once a day
(--filter-list-interval) and within a minute of the dashboard's "Update now". Each cycle then downloads the
blocked-services catalog and refreshes the turned-on services' categories (controller/service_catalog_sync.py).

Fetching is common/category_fetch.py's: public-only redirects (internal #102), 20 s for each wait and 5 minutes in
all, 64 MiB cap; an included file is fetched the same way.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Callable, Collection

import category_fetch
import db
import hashed_set
from client_refs import ClientDirectory
from filter_lists import (
    SOURCE_LINES_PER_ENTRY, RUN_NOW_SETTING, FilterListFiles, ListSource, RuleLine, RuleOrigins, SkipCounts,
)
from filterlist_parser import ClientNames, FilterListParser, FilterRule
from filterlist_preprocess import ExpandedList, IncludeError, ListPreprocessor
from periodic import PeriodicTask, RunNowRequest
from service_catalog_sync import ServiceCatalogSync

log = logging.getLogger("controller.filter_lists_sync")

# How often the loop checks whether an update is due.
TICK_SECONDS = 60.0

# Each FilterRule.match as the kind of a .rules line. A suffix or exact rule with options is a line too.
_RULE_KINDS = {"regex": "R", "ip": "I", "suffix": "S", "exact": "E"}

# After an update that failed (not a fetch: a full disk, a refused folder), the next try waits this long, so a
# lasting fault doesn't download every list once a minute. A new "Update now" still runs at the next check.
RETRY_SECONDS = 900.0


@dataclass(frozen=True)
class CompiledList:
    """One list as the plugin reads it: hashed-set entries for its plain suffix and exact rules (flags exact,
    allow, important, badfilter), .rules lines for every other rule with its options, and its counts: the
    rules, the skipped ones by reason and the lines a !#if left out. `origins` says which line of the text
    each entry and .rules line came from (Check a name)."""

    entries: tuple[int, ...]
    rules: tuple[RuleLine, ...]
    rule_count: int
    skipped_by: SkipCounts
    excluded: int = 0
    origins: RuleOrigins = RuleOrigins()

    @classmethod
    def of(
        cls, text: str, allowlist: bool, excluded: Collection[int] = (), clients: ClientNames | None = None,
        fetched: bool = False,
    ) -> CompiledList:
        """`text` compiled; `excluded` holds the numbers of its lines a !#if left out, `clients` resolves its
        $client names (none: every name is unknown); `fetched` marks a list with an address, whose custom
        answers may not give home-network addresses."""
        parsed = FilterListParser(allowlist=allowlist, excluded=excluded, clients=clients, fetched=fetched).parse(text)

        entries: set[int] = set()
        entry_lines: dict[tuple[str, int], list[int]] = {}
        rules: list[RuleLine] = []
        rule_lines: list[int] = []
        for rule in parsed.rules:
            if rule.match in ("suffix", "exact") and not rule.modifiers.keyed:
                flags = cls._flags(rule)
                entries.add(hashed_set.SetEntry(rule.value, flags).value)
                lines = entry_lines.setdefault((rule.value, flags), [])
                if len(lines) < SOURCE_LINES_PER_ENTRY:
                    lines.append(rule.line)
            else:
                kind = _RULE_KINDS[rule.match]
                rules.append(RuleLine(rule.allow, rule.important, kind, rule.value, rule.modifiers.fields()))
                rule_lines.append(rule.line)

        origins = RuleOrigins(
            tuple((name, flags, tuple(lines)) for (name, flags), lines in sorted(entry_lines.items())),
            tuple(rule_lines),
        )
        return cls(tuple(sorted(entries)), tuple(rules), len(parsed.rules), SkipCounts(parsed.skipped_by),
                   parsed.excluded, origins)

    @property
    def skipped(self) -> int:
        return self.skipped_by.total

    @property
    def digest(self) -> str:
        """SHA-256 over what the two files hold, so comment-only changes keep the list's version."""
        body = "\n".join([*(f"{entry:016x}" for entry in self.entries), *(rule.text for rule in self.rules)])
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    @staticmethod
    def _flags(rule: FilterRule) -> int:
        flags = hashed_set.FLAG_EXACT if rule.match == "exact" else 0
        if rule.allow:
            flags |= hashed_set.FLAG_ALLOW
        if rule.important:
            flags |= hashed_set.FLAG_IMPORTANT
        if rule.modifiers.badfilter:
            flags |= hashed_set.FLAG_BADFILTER
        return flags


class FilterListSync:
    """One update of every enabled list: fetched (or read from rules_text) with its includes, compiled
    and, when its rules or its files changed, written under a new version; its row gets the counts, the
    time and no error. A failed fetch, of the list or of one of its includes, an include the list can't
    have or any unexpected error in reading it is recorded on that list's row only, and its last files
    stay in force; a database or disk error ends the update. The files of lists
    that are no longer enabled are deleted. $client names resolve against the household as it is when the
    run starts (`clients`, read once per run unless given)."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        files: FilterListFiles,
        fetch: Callable[[str], str] | None = None,
        preprocessor: ListPreprocessor | None = None,
        clients: ClientNames | None = None,
    ) -> None:
        self._conn = conn
        self._files = files
        self._fetch = fetch if fetch is not None else category_fetch._fetch
        self._preprocessor = preprocessor if preprocessor is not None else ListPreprocessor(self._fetch)
        self._clients = clients

    def run_once(self) -> dict[str, int]:
        """{list name: rule count} for each list updated this time."""
        rows = self._conn.execute("SELECT * FROM filter_lists WHERE enabled = 1 ORDER BY id").fetchall()
        clients = self._clients if self._clients is not None else ClientDirectory.load(self._conn)

        updated: dict[str, int] = {}
        for row in rows:
            try:
                expanded = self._expanded(row)
                compiled = CompiledList.of(
                    expanded.text, bool(row["allowlist"]), expanded.excluded, clients, fetched=row["url"] is not None)
            except (category_fetch.CategoryFetchError, IncludeError) as exc:
                self._refuse(row, str(exc))
                continue
            except Exception as exc:
                log.exception("filter list %r couldn't be read", row["name"])
                self._refuse(row, f"unexpected error: {exc!r}; the last update stays in force")
                continue

            if row["url"] is not None and compiled.rule_count == 0 and row["rule_count"] > 0:
                # An empty or garbled answer (an error page served as 200, a cut-off download) would replace a
                # working list with nothing; it keeps its last files instead, like a failed fetch.
                self._refuse(row, f"{row['url']} returned no rules; the last update stays in force")
                continue
            updated[row["name"]] = self._store(row, compiled, expanded.text)

        # A list is no longer enabled: its files go once the policy on disk stops naming it too, so a DNS server
        # restarting in between still finds what that policy names.
        for list_id in self._files.list_ids() - {row["id"] for row in rows} - self._files.named_by_policy():
            self._files.remove(list_id)
        return updated

    def _expanded(self, row: sqlite3.Row) -> ExpandedList:
        """The row's list with its includes read and its conditions applied."""
        text = row["rules_text"] if row["url"] is None else self._fetch(row["url"])
        expanded = self._preprocessor.expand(text or "", row["url"])
        if expanded.includes:
            log.info("filter list %r includes %d files", row["name"], len(expanded.includes))
        return expanded

    def _refuse(self, row: sqlite3.Row, error: str) -> None:
        log.warning("filter list %r not updated: %s", row["name"], error)
        self._conn.execute("UPDATE filter_lists SET last_error = ? WHERE id = ?", (error, row["id"]))

    def _store(self, row: sqlite3.Row, compiled: CompiledList, text: str) -> int:
        version = row["rules_version"]
        if compiled.digest != row["last_hash"] or self._files.version(row["id"]) != version:
            # 1 to 2**63 - 1: the plugin reads versions as signed 64-bit numbers, and 0 means never compiled.
            version = secrets.randbelow(hashed_set.MAX_VERSION) + 1
            names = self._files.write(row["id"], version, compiled.entries, compiled.rules)
            log.info(
                "filter list %r compiled: %d names, %d other rules, version %d",
                row["name"], names, len(compiled.rules), version,
            )
        if self._files.source_version(row["id"]) != version:
            self._keep_source(row, version, ListSource(text, compiled.origins))

        self._conn.execute(
            "UPDATE filter_lists SET rule_count = ?, skipped_count = ?, skipped_by = ?, excluded_count = ?, "
            "last_synced_at = ?, last_error = NULL, last_hash = ?, rules_version = ? WHERE id = ?",
            (compiled.rule_count, compiled.skipped, compiled.skipped_by.text, compiled.excluded, db.now_iso(),
             compiled.digest, version, row["id"]),
        )
        return compiled.rule_count

    def _keep_source(self, row: sqlite3.Row, version: int, source: ListSource) -> None:
        """The list's text for Check a name, under its files' version; a failure loses only that."""
        try:
            kept = self._files.write_source(row["id"], version, source)
        except OSError as exc:
            log.warning("filter list %r: its text wasn't kept: %s", row["name"], exc)
            return
        if not kept:
            log.info("filter list %r is too long to keep its text (%d characters)", row["name"], source.size)


class SyncSchedule:
    """When the lists are updated: at the first check, then once `interval` seconds have passed since the
    last update, and at the next check after each new "Update now" (a RUN_NOW_SETTING value not yet seen).
    After a failed update, not before RETRY_SECONDS have passed, unless a new "Update now" comes."""

    def __init__(self, interval: float, seen_request: str, clock: Callable[[], float] = time.monotonic) -> None:
        if interval <= 0:
            raise ValueError(f"the filter-list interval must be positive, got {interval}")
        self._interval = interval
        self._seen_request = seen_request
        self._clock = clock
        self._last_run: float | None = None
        self._retry_at: float | None = None

    def due(self, requested: str) -> bool:
        if requested != self._seen_request:
            return True
        if self._retry_at is not None:
            return self._clock() >= self._retry_at
        return self._last_run is None or self._clock() - self._last_run >= self._interval

    def ran(self, requested: str) -> None:
        """Records a finished update and the request it answered."""
        self._seen_request = requested
        self._last_run = self._clock()
        self._retry_at = None

    def failed(self, requested: str) -> None:
        """Records an update that raised: the request it tried counts as seen, and the next try waits."""
        self._seen_request = requested
        self._retry_at = self._clock() + RETRY_SECONDS


def run_loop(
    interval: float,
    directory: str,
    on_error: Callable[[Exception], None] | None = None,
    on_success: Callable[[], None] | None = None,
) -> PeriodicTask:
    """FilterListSync whenever SyncSchedule says so, checked every TICK_SECONDS on its own thread with a
    connection opened on that thread (sqlite3 connections are thread-affine), then ServiceCatalogSync on the
    same request. A database error in either raises out of the task: the request stays unconsumed and the next
    tick retries. The "Update now" value already stored is read here first, so a restart doesn't take an old
    press for a new one."""
    schedule = SyncSchedule(interval, RunNowRequest.stored(RUN_NOW_SETTING))

    files = FilterListFiles(directory)

    def task(conn: sqlite3.Connection) -> None:
        requested = db.get_setting(conn, RUN_NOW_SETTING, "") or ""
        if schedule.due(requested):
            try:
                FilterListSync(conn, files).run_once()
                ServiceCatalogSync.build(conn).run_once()
            except Exception:
                schedule.failed(requested)
                raise
            schedule.ran(requested)

    return PeriodicTask.with_connection(
        TICK_SECONDS, task, thread_name="filter-list-fetch", on_error=on_error, on_success=on_success
    )
