#!/usr/bin/env python3
"""Turns the OptiGate DNS App's events (/config/dns/events; docs/backend/
dns-plugin.md, "Files on /config/dns") into Report rows, refreshes the
bindings of the devices that made the lookups, adds its lookup counts
(/config/dns/counts) to the Report's traffic figures (internal #145), and runs
the Report's retention (internal #104).

Each event line becomes at most one access_log row, through
logging_util.write_access(), each file's rows in one transaction:
  block, dns_hard_deny          -> blocked; domain = the queried name
  block, dns_category_deny      -> blocked; block_source = the category's name
  block, dns_native_filter_deny -> blocked; block_source = the list's name,
                                   or "Filter list" when it is unknown
  block, dns_rebinding_deny     -> blocked; domain = the queried name
  resolved                      -> dns_tier_allowed, only for a tracked
                                   device; domain = SiteKey(name).value
  rewrite, dns_filter_rewrite   -> dns_filter_rewrite (a list's custom
                                   answer), allowed, only for a tracked
                                   device; block_source = the list's name
Unknown kinds, and block reasons ReportRowWriter has no rule for, write
nothing. The plugin copies the reason the Python rule builders gave each
rule (controller/dns_rules.py), so unlike a query-log back-fill nothing
here needs a block-page IP.

Each counts line adds to traffic_counts (TrafficCounter), by kind:
  allowed                           -> allowed
  blocked, dns_category_deny        -> own_rule, named after the category
  blocked, dns_hard_deny            -> own_rule
  blocked, dns_native_filter_deny   -> unwanted, named after the list
  blocked, any other reason or none -> system (rebinding that leaves no
                                       address, anti-DoH, a player's deny)
The HTTPS-record strip is no block: the DNS App counts it as an allowed lookup.

Runs in the always-on dashboard. Reads only finished files (never
pending.jsonl), oldest first, and deletes each once its rows or counts are
written.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

import db
import device_identity
import dns_layout
import identity
import logging_util
import matching
import policy_snapshot
import traffic_counts
from access_log_writer import AccessLogEntry

log = logging.getLogger("dashboard.dns_report_sync")

DEFAULT_INTERVAL_SECONDS = 5.0

# The access_log reasons DNS-tier Report rows carry (docs/database/schema.md,
# "Access-log reason values").
REASON_HARD_DENY = "dns_hard_deny"
REASON_CATEGORY = "dns_category_deny"
REASON_NATIVE = "dns_native_filter_deny"
REASON_REBINDING = "dns_rebinding_deny"
REASON_ALLOWED = "dns_tier_allowed"
REASON_REWRITE = "dns_filter_rewrite"

# The Report's source for a filter-list block whose list is unknown or was deleted since.
UNNAMED_FILTER_LIST = "Filter list"

KIND_BLOCK = "block"
KIND_RESOLVED = "resolved"
KIND_REWRITE = "rewrite"
KINDS = (KIND_BLOCK, KIND_RESOLVED, KIND_REWRITE)

# The lines of a counts file (docs/backend/dns-plugin.md, "Files on /config/dns").
COUNT_ALLOWED = "allowed"
COUNT_BLOCKED = "blocked"
COUNT_DROPPED = "dropped"
COUNT_KINDS = (COUNT_ALLOWED, COUNT_BLOCKED, COUNT_DROPPED)
# More than a minute of any household's lookups: a bigger count isn't the plugin's.
MAX_COUNT = 1_000_000_000

# Retention (internal #104): allowed-traffic
# samples and filter lists' custom answers 30 days, filter-list blocks 30
# days, every other access_log row a
# year (never one with a pending approval request), network_events 90 days,
# traffic_counts its own RETENTION_DAYS (internal #145); checked at most once an
# hour. The Report reads the first three to say what a long period can show
# (services/report.py).
ALLOWED_RETENTION_DAYS = 30
NATIVE_BLOCK_RETENTION_DAYS = 30
ACCESS_LOG_RETENTION_DAYS = 365
_NETWORK_EVENT_RETENTION_DAYS = 90
# A time request or added time counts for one household day; past days are
# kept a while so a question about a recent one can still be answered (internal #463).
_SCREEN_TIME_RETENTION_DAYS = 90
_PRUNE_INTERVAL_SECONDS = 60 * 60

# The plugin closes a file at 500 lines of well under 1 KB each, so a bigger
# file isn't one of its files and is never read into memory.
MAX_FILE_BYTES = 1024 * 1024
# The plugin closes about one file every 2 s, so a cycle normally sees a few;
# a backlog (the dashboard was down) drains this many per 5 s cycle.
MAX_FILES_PER_CYCLE = 200
# How long a file that failed for any reason but a lock waits for its next
# try (internal #817). The plugin deletes the oldest files past its own cap.
FAILED_FILE_RETRY_SECONDS = 10 * 60
# The largest whole number SQLite holds: no row has a larger id.
MAX_ROW_ID = 2**63 - 1

# Directory descriptors (open a folder, then open, list and delete inside it)
# exist on Linux, where the dashboard runs; not on Windows.
_DIR_FDS_SUPPORTED = (
    hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")
    and os.open in os.supports_dir_fd and os.unlink in os.supports_dir_fd and os.scandir in os.supports_fd
)

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
HOUR_FORMAT = "%Y-%m-%dT%H"
_HOUR = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}")
_REASON = re.compile(r"[a-z_]{1,64}")
# What a normalized query name can be, as the plugin and controller/dns_rules.py
# write names: anything else never reaches access_log, the Report or Approve.
_NAME = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*")
_SECONDS_PER_DAY = 86400
_SITE_LABELS = 2


@dataclass(frozen=True)
class SiteKey:
    """Coarse "site" grouping for the allowed-traffic back-fill's dedupe
    key -- deliberately NOT a real public-suffix-aware registrable-domain
    computation (this project has no PSL dependency, and common/ modules
    stay stdlib-only, see common/auth.py's own docstring on why). Takes
    the last two dot-separated labels (`www.crunchyroll.com` ->
    `crunchyroll.com`, `static.cdn.example.org` -> `example.org`), which
    is wrong for a handful of multi-part public suffixes (`foo.co.uk` ->
    `co.uk`) but harmless here: this key only decides how many rows one
    site's traffic can write to a best-effort Report sample within
    log_access()'s existing 5-minute dedupe window, never an enforcement
    decision -- matching.find_domain()'s anchored-suffix regex is what
    actually decides policy, completely unaffected by this."""

    hostname: str

    @property
    def value(self) -> str:
        labels = self.hostname.split(".")
        return ".".join(labels[-_SITE_LABELS:]) if len(labels) >= _SITE_LABELS else self.hostname


class ManagedHardDeny:
    """Whether a hostname is something THIS project would currently
    hard-deny -- a `mode='bump'`/`'splice'` domain, or a domain in any
    category. Guards against attributing an admin's own unrelated local
    DNS name (which could point anywhere, including this box's own IP) to
    this project. Deliberately a coarse membership check, not a
    re-derivation of the DNS policy's full per-device/per-schedule
    scoping: the device only reached the block page because its DNS
    answer already was `block_page_ip` -- this check just confirms the
    domain is ours to claim at all."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def covers(self, hostname: str) -> bool:
        domain = policy_snapshot.SHARED.get(self._conn).find_domain(hostname)
        if domain is not None and domain["mode"] in ("bump", "splice"):
            return True
        return bool(matching.find_categories_for_hostname(self._conn, hostname))


class _JsonLine:
    """One line of a plugin file as a JSON object, with the field checks
    DnsEvent and CountLine share."""

    def __init__(self, fields: dict) -> None:
        if not isinstance(fields, dict):
            raise TypeError("a plugin line is a JSON object")
        self._fields = fields

    @classmethod
    def parse(cls, line: bytes) -> _JsonLine | None:
        try:
            fields = json.loads(line)
        except (ValueError, RecursionError):  # ValueError includes UnicodeDecodeError
            return None
        try:
            return cls(fields)
        except TypeError:
            return None

    def get(self, key: str) -> object:
        return self._fields.get(key)

    def text(self, key: str) -> str | None:
        value = self._fields.get(key)
        return value if isinstance(value, str) else None

    def id(self, key: str) -> int | None:
        return self.as_id(self._fields.get(key))

    def client(self) -> str | None:
        """The address the plugin decided on (docs/backend/dns-plugin.md,
        "The decision order", step 1): an IPv4-mapped IPv6 address becomes
        its IPv4 address. None when the field isn't text; ValueError when
        it isn't an address."""
        client = self.text("client")
        if client is None:
            return None
        address = ipaddress.ip_address(client)
        mapped = getattr(address, "ipv4_mapped", None)
        return str(mapped or address)

    @staticmethod
    def as_id(value: object) -> int | None:
        if not isinstance(value, int) or isinstance(value, bool):
            return None
        return value if 0 < value <= MAX_ROW_ID else None


@dataclass(frozen=True)
class DnsEvent:
    """One line of an events file, checked when built. `ts` is UTC in
    db.now_iso() form, `client` an IP address, `name` lower case without
    the trailing dot."""

    ts: str
    client: str
    name: str
    kind: str
    reason: str | None = None
    category: int | None = None
    list_id: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown event kind {self.kind!r}")
        if not _TIMESTAMP.fullmatch(self.ts):
            raise ValueError(f"malformed event time {self.ts!r}")
        datetime.strptime(self.ts, TIMESTAMP_FORMAT)  # rejects month 13 and the like
        if not 0 < len(self.name) <= dns_layout.MAX_NAME_LENGTH:
            raise ValueError("an event name has 1-253 characters")
        if not _NAME.fullmatch(self.name):
            raise ValueError(f"an event name is a lower-case DNS name, not {self.name!r}")
        ipaddress.ip_address(self.client)

    @classmethod
    def parse(cls, line: bytes) -> DnsEvent | None:
        """The event on one line, or None when the line is malformed or of
        an unknown kind. `qtype` isn't read: it may be any record-type name
        (MX, SRV, ...), and no row depends on it."""
        fields = _JsonLine.parse(line)
        if fields is None:
            return None

        name = fields.text("name")
        if fields.text("client") is None or name is None:
            return None

        try:
            return cls(
                ts=fields.get("ts"),
                client=fields.client(),
                name=name.rstrip(".").lower(),
                kind=fields.get("kind"),
                reason=fields.text("reason"),
                category=fields.id("category"),
                list_id=fields.id("list"),
            )
        except (ValueError, TypeError):
            return None


@dataclass(frozen=True)
class CountLine:
    """One line of a counts file, checked when built: a client's allowed
    lookups or its blocks for one reason, category and list in one UTC
    hour (`hour` like '2026-10-29T18'), or how many counts the plugin
    dropped past its cap (no hour or client)."""

    kind: str
    count: int
    hour: str | None = None
    client: str | None = None
    reason: str | None = None
    category: int | None = None
    list_id: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in COUNT_KINDS:
            raise ValueError(f"unknown count kind {self.kind!r}")
        if _JsonLine.as_id(self.count) is None or not 0 < self.count <= MAX_COUNT:
            raise ValueError(f"a count is 1-{MAX_COUNT}, not {self.count!r}")
        if self.kind == COUNT_DROPPED:
            return
        if not isinstance(self.hour, str) or not _HOUR.fullmatch(self.hour):
            raise ValueError(f"malformed count hour {self.hour!r}")
        datetime.strptime(self.hour, HOUR_FORMAT)  # rejects month 13 and the like
        ipaddress.ip_address(self.client)
        if self.reason is not None and not _REASON.fullmatch(self.reason):
            raise ValueError(f"malformed count reason {self.reason!r}")

    @classmethod
    def parse(cls, line: bytes) -> CountLine | None:
        """The count on one line, or None when the line is malformed or of an unknown kind."""
        fields = _JsonLine.parse(line)
        if fields is None:
            return None

        try:
            return cls(
                kind=fields.get("kind"),
                count=fields.get("count"),
                hour=fields.get("hour"),
                client=fields.client(),
                reason=fields.text("reason"),
                category=fields.id("category"),
                list_id=fields.id("list"),
            )
        except (ValueError, TypeError):
            return None


class RuleNames:
    """The names of the categories and filter lists events and counts
    refer to, each looked up once for as long as this object lives; None
    for no id or a row deleted since."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._categories: dict[int, str | None] = {}
        self._filter_lists: dict[int, str | None] = {}

    def category(self, category_id: int | None) -> str | None:
        if category_id is None:
            return None
        if category_id not in self._categories:
            row = self._conn.execute("SELECT name FROM categories WHERE id = ?", (category_id,)).fetchone()
            self._categories[category_id] = row["name"] if row is not None else None
        return self._categories[category_id]

    def filter_list(self, list_id: int | None) -> str | None:
        if list_id is None:
            return None
        if list_id not in self._filter_lists:
            row = self._conn.execute("SELECT name FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
            self._filter_lists[list_id] = row["name"] if row is not None else None
        return self._filter_lists[list_id]


class EventFiles:
    """The plugin's finished files in one folder, events/ (the default) or
    counts/, <unix-nanos>.jsonl, oldest first (the names are 19 digits, so
    name order is time order), each line read with `parse`. pending.jsonl
    is still being written and is never touched, nor any file that doesn't
    end in .jsonl (the plugin's counts/pending-*.tmp). Only regular files are listed and
    they are opened without following links: the plugin parses LAN
    traffic, and this process holds the database.

    The folder itself is never followed either: where the OS allows it
    (Linux), it is opened once per cycle with O_DIRECTORY|O_NOFOLLOW and
    every listing, open and delete goes through that descriptor, so a link
    put in place of events/ can't point the dashboard at another folder;
    elsewhere a linked folder is refused."""

    def __init__(
        self, directory: str, folder: str = dns_layout.EVENTS_DIR,
        parse: Callable[[bytes], object | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not directory:
            raise ValueError("EventFiles needs a directory")
        self._folder = os.path.join(directory, folder)
        self._name = folder
        self._parse = parse or DnsEvent.parse
        self._warned: set[str] = set()
        # Files whose rows are written but that couldn't be deleted: only the
        # delete is tried again, never the rows, and they are warned about once.
        self._undeletable: set[str] = set()
        self._clock = clock
        # Files that failed, and when each is tried again.
        self._put_off: dict[str, float] = {}
        self._dir_fd: int | None = None

    def finished(self) -> list[str]:
        """At most MAX_FILES_PER_CYCLE of the oldest finished files, without those put off."""
        self.close()
        try:
            names = self._list()
        except FileNotFoundError:
            return []
        paths = [os.path.join(self._folder, name) for name in sorted(names)]
        for path in [p for p in paths if p in self._undeletable]:
            if self.remove(path):
                self._undeletable.discard(path)
        paths = [p for p in paths if p not in self._undeletable]
        self._warned &= set(paths)
        now = self._clock()
        self._put_off = {path: due for path, due in self._put_off.items() if path in paths and due > now}
        return [path for path in paths if path not in self._put_off][:MAX_FILES_PER_CYCLE]

    def put_off(self, path: str) -> None:
        """Leaves a file that failed alone for FAILED_FILE_RETRY_SECONDS."""
        self._put_off[path] = self._clock() + FAILED_FILE_RETRY_SECONDS

    def close(self) -> None:
        if self._dir_fd is not None:
            os.close(self._dir_fd)
            self._dir_fd = None

    def _list(self) -> list[str]:
        if _DIR_FDS_SUPPORTED:
            try:
                self._dir_fd = os.open(self._folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            except OSError as exc:
                if isinstance(exc, FileNotFoundError):
                    raise
                self._warn_folder(exc)
                return []
            with os.scandir(self._dir_fd) as listing:
                return [entry.name for entry in listing if self._is_finished(entry)]

        if os.path.islink(self._folder):
            self._warn_folder(OSError("it is a link"))
            return []
        with os.scandir(self._folder) as listing:
            return [entry.name for entry in listing if self._is_finished(entry)]

    def _warn_folder(self, exc: OSError) -> None:
        if self._folder not in self._warned:
            self._warned.add(self._folder)
            log.warning("DNS %s folder %s isn't a plain folder (%s); not reading it", self._name, self._folder, exc)

    def read(self, path: str) -> list | None:
        """The file's well-formed lines, parsed; None when it can't be read
        (left in place, one warning per file); [] for a file too big to be
        the plugin's, so the caller deletes it unread."""
        try:
            data = self._read_bytes(path)
        except OSError as exc:
            if path not in self._warned:
                self._warned.add(path)
                log.warning("can't read DNS %s file %s, left for the next cycle: %s",
                            self._name, os.path.basename(path), exc)
            return None

        if len(data) > MAX_FILE_BYTES:
            log.warning("DNS %s file %s is over %d bytes, so it isn't the DNS App's; deleting it unread",
                        self._name, os.path.basename(path), MAX_FILE_BYTES)
            return []

        parsed = (self._parse(line) for line in data.splitlines())
        return [line for line in parsed if line is not None]

    def remove(self, path: str) -> bool:
        """Deletes a file whose rows are written; whether it is gone. A file
        that can't be deleted is warned about once and never read again."""
        try:
            if self._dir_fd is not None:
                os.unlink(os.path.basename(path), dir_fd=self._dir_fd)
            else:
                os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            if path not in self._undeletable:
                self._undeletable.add(path)
                log.warning("DNS %s file %s is read but can't be deleted (is %s/ writable for gid 13?): %s",
                            self._name, os.path.basename(path), self._name, exc)
            return False
        return True

    @staticmethod
    def _is_finished(entry: os.DirEntry) -> bool:
        return (
            entry.name.endswith(".jsonl")
            and entry.name != dns_layout.PENDING_EVENTS_FILE
            and entry.is_file(follow_symlinks=False)
        )

    def _read_bytes(self, path: str) -> bytes:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        if self._dir_fd is not None:
            descriptor = os.open(os.path.basename(path), flags, dir_fd=self._dir_fd)
        else:
            descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as file:
            return file.read(MAX_FILE_BYTES + 1)


@dataclass(frozen=True)
class ReportRow:
    """What one event puts on the Report."""

    domain: str
    allowed: bool
    reason: str
    block_source: str | None = None


class ReportRowWriter:
    """Builds and writes the access_log row for one event, attributed to
    whichever device holds the client's address now (the identity calls
    every other block path makes)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        # Set for the length of one entries() call: each client and name looked up once per file.
        self._identities: dict[str, tuple] | None = None
        self._names: RuleNames | None = None

        # The block reasons the Report shows, each with the rule that builds
        # its row (docs/dashboard/side-services.md, "DNS App events"). Any
        # other reason writes nothing.
        self._block_rows: dict[str, Callable[[DnsEvent], ReportRow | None]] = {
            REASON_HARD_DENY: self._hard_deny_row,
            REASON_CATEGORY: self._category_row,
            REASON_NATIVE: self._filter_list_row,
            REASON_REBINDING: self._rebinding_row,
        }

    def write(self, event: DnsEvent) -> bool:
        """Writes one event's row on its own; whether it had one.
        write_access() may still fold it into an identical row from the
        five minutes around it."""
        entry = self.entry(event)
        if entry is None:
            return False

        self.write_entries([entry])
        return True

    def entries(self, events: Iterable[DnsEvent]) -> list[AccessLogEntry]:
        """The rows a file's events put on the Report, each client's identity
        and each category's and filter list's name looked up once for the file."""
        self._identities = {}
        self._names = RuleNames(self._conn)
        try:
            return [entry for entry in map(self.entry, events) if entry is not None]
        finally:
            self._identities = None
            self._names = None

    def entry(self, event: DnsEvent) -> AccessLogEntry | None:
        """The row the event puts on the Report, or None. Called outside any
        transaction: resolve_device() opens its own to heal an orphaned
        binding."""
        row = self._row(event)
        if row is None:
            return None

        known, user_id, username, device_id = self._identity(event.client)
        if row.allowed and not known:
            return None  # an allowed lookup is only worth a row for a device OptiGate tracks

        return AccessLogEntry(
            user_id=user_id,
            username=username,
            domain=row.domain,
            path=None,
            allowed=row.allowed,
            reason=row.reason,
            device_id=device_id,
            ip_address=event.client,
            block_source=row.block_source,
            ts=event.ts,
        )

    def write_entries(self, entries: Iterable[AccessLogEntry]) -> None:
        """Each row through write_access()'s dedupe check, inside the
        caller's transaction when there is one. A lock error is raised,
        never dropped, so that transaction rolls back whole."""
        for entry in entries:
            logging_util.write_access(self._conn, **asdict(entry))

    def _identity(self, client: str) -> tuple:
        """(whether a device holds the address, user_id, username, device_id)."""
        cache = self._identities
        if cache is not None and client in cache:
            return cache[client]
        device = device_identity.resolve_device(self._conn, client)
        user = device_identity.resolve_user_for_device(self._conn, device)
        identity_ = (device is not None, *device_identity.log_identity_fields(device, user))
        if cache is not None:
            cache[client] = identity_
        return identity_

    def _rule_names(self) -> RuleNames:
        return self._names if self._names is not None else RuleNames(self._conn)

    def _row(self, event: DnsEvent) -> ReportRow | None:
        if event.kind == KIND_RESOLVED:
            return ReportRow(SiteKey(event.name).value, True, REASON_ALLOWED)
        if event.kind == KIND_REWRITE:
            return self._rewrite_row(event) if event.reason == REASON_REWRITE else None

        rule = self._block_rows.get(event.reason or "")
        return rule(event) if rule is not None else None

    def _hard_deny_row(self, event: DnsEvent) -> ReportRow:
        return ReportRow(event.name, False, REASON_HARD_DENY)

    def _rebinding_row(self, event: DnsEvent) -> ReportRow:
        """The public name that answered with a home-network address."""
        return ReportRow(event.name, False, REASON_REBINDING)

    def _category_row(self, event: DnsEvent) -> ReportRow | None:
        """Named after the category; no row without one, or when it was deleted since."""
        name = self._rule_names().category(event.category)
        if name is None:
            return None
        return ReportRow(event.name, False, REASON_CATEGORY, name)

    def _rewrite_row(self, event: DnsEvent) -> ReportRow:
        """A list's custom answer: the device got an answer, so an allowed row, named after the list."""
        name = self._rule_names().filter_list(event.list_id)
        return ReportRow(event.name, True, REASON_REWRITE, name or UNNAMED_FILTER_LIST)

    def _filter_list_row(self, event: DnsEvent) -> ReportRow:
        """Named after the list that blocked; UNNAMED_FILTER_LIST when the event names none or the list
        was deleted since. Always a row: NativeFreeRules (internal #38) reads these rows."""
        name = self._rule_names().filter_list(event.list_id)
        return ReportRow(event.name, False, REASON_NATIVE, name or UNNAMED_FILTER_LIST)


class BindingRefresher:
    """Marks each client's active binding as seen at its newest event
    (identity.touch_binding_by_ip, source 'adguard', which now means "seen
    in DNS lookups"). Never creates a binding: DNS carries no MAC."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def refresh(self, events: Iterable[DnsEvent]) -> int:
        newest: dict[str, str] = {}
        for event in events:
            if event.ts > newest.get(event.client, ""):
                newest[event.client] = event.ts

        refreshed = 0
        for client, seen_at in newest.items():
            if identity.touch_binding_by_ip(self._conn, client, seen_at):
                refreshed += 1
        return refreshed


class TrafficCounter:
    """A counts file's lines as traffic_counts rows (internal #145), each client
    attributed to whichever device holds its address now. Each device and
    name is looked up once per file."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def tally(self, lines: Iterable[CountLine]) -> traffic_counts.Tally:
        """Called outside any transaction: resolve_device() opens its own to
        heal an orphaned binding."""
        tally = traffic_counts.Tally()
        devices: dict[str, int | None] = {}
        names = RuleNames(self._conn)

        def device_id(client: str) -> int | None:
            if client not in devices:
                device = device_identity.resolve_device(self._conn, client)
                devices[client] = device["id"] if device is not None else None
            return devices[client]

        for line in lines:
            if line.kind == COUNT_DROPPED:
                log.warning("the DNS App dropped %d lookup count(s) past its cap; the Report's figures miss them",
                            line.count)
                continue
            if line.kind == COUNT_ALLOWED:
                kind, label = traffic_counts.ALLOWED, None
            elif line.reason == REASON_CATEGORY:
                kind, label = traffic_counts.OWN_RULE, names.category(line.category)
            elif line.reason == REASON_HARD_DENY:
                kind, label = traffic_counts.OWN_RULE, None
            elif line.reason == REASON_NATIVE:
                kind, label = traffic_counts.UNWANTED, names.filter_list(line.list_id) or UNNAMED_FILTER_LIST
            else:
                kind, label = traffic_counts.SYSTEM, None
            tally.add(line.hour, device_id(line.client), kind, label, count=line.count)
        return tally


class RetentionPruner:
    """Runs the retention deletes at most once per interval, the first time
    on the first call. Nothing gates it: it once ran only after a
    successful query-log poll, so an unreachable DNS server stopped all
    retention (internal #104)."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        interval: float = _PRUNE_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if interval <= 0:
            raise ValueError(f"interval must be positive, got {interval}")
        self._conn = conn
        self._interval = interval
        self._clock = clock
        self._last_run: float | None = None

    def run_if_due(self) -> int:
        now = self._clock()
        if self._last_run is not None and now - self._last_run < self._interval:
            return 0

        pruned = self.prune_allowed() + self.prune_old()
        # The Report's hourly lookup counts (internal #145) age out on the same pass.
        traffic_counts.prune(self._conn)
        # The hourly planner-statistics refresh (internal #166) rides on this pass.
        db.optimize(self._conn)
        self._last_run = now
        if pruned:
            log.info("pruned %d access_log/network_events row(s) past their retention windows", pruned)
        return pruned

    def prune_allowed(self, *, retention_days: int = ALLOWED_RETENTION_DAYS) -> int:
        """Deletes `dns_tier_allowed` and `dns_filter_rewrite` rows older than
        `retention_days` -- keeps the routine-traffic sample from growing
        access_log without bound (see module docstring). Only ever touches
        this module's own allowed rows; blocks and network_events are aged out, on
        much longer windows, by prune_old(). Deleted a chunk at a time,
        so a backlog never holds the write lock for long (internal #166). Returns
        the number of rows deleted.
        """
        cutoff = db.iso_secs_ago(retention_days * _SECONDS_PER_DAY)
        return db.delete_in_chunks(
            self._conn, "access_log", "reason IN (?, ?) AND ts < ?", (REASON_ALLOWED, REASON_REWRITE, cutoff))

    def prune_old(self) -> int:
        """Time-based retention for access_log and network_events (internal #104);
        see the retention constants above. Returns the number of rows
        deleted."""
        deleted = 0
        for where, days in (
            ("reason = ? AND ts < ? AND approval_requested_at IS NULL", NATIVE_BLOCK_RETENTION_DAYS),
            ("reason IS NOT ? AND ts < ? AND approval_requested_at IS NULL", ACCESS_LOG_RETENTION_DAYS),
        ):
            cutoff = db.iso_secs_ago(days * _SECONDS_PER_DAY)
            deleted += db.delete_in_chunks(self._conn, "access_log", where, (REASON_NATIVE, cutoff))
        network_cutoff = db.iso_secs_ago(_NETWORK_EVENT_RETENTION_DAYS * _SECONDS_PER_DAY)
        deleted += db.delete_in_chunks(self._conn, "network_events", "observed_at < ?", (network_cutoff,))
        return deleted + self._prune_screen_time()

    def _prune_screen_time(self) -> int:
        """Time requests and added time for household days long past. A day
        a few hours off UTC is still far inside the window."""
        cutoff_day = (datetime.now(timezone.utc) - timedelta(days=_SCREEN_TIME_RETENTION_DAYS)).date().isoformat()
        # extra_time first: it points at its request.
        return sum(
            db.delete_in_chunks(self._conn, table, "day < ?", (cutoff_day,))
            for table in ("extra_time", "time_requests")
        )


class EventsFeed:
    """Each finished events file becomes Report rows and binding refreshes."""

    name = "events"

    def __init__(self, conn: sqlite3.Connection, files: EventFiles, rows: ReportRowWriter,
                 bindings: BindingRefresher) -> None:
        self._conn = conn
        self.files = files
        self._rows = rows
        self._bindings = bindings

    def consume(self, path: str) -> int:
        """The Report rows written from the file."""
        events = self.files.read(path)
        if events is None:
            return 0

        # Identities first: resolve_device() can open its own transaction
        # to heal a binding, so it never runs inside the one below.
        entries = self._rows.entries(events)
        if events:
            # One short transaction per file: its rows and its binding
            # refreshes (internal #166). A lock error rolls the file back, and
            # the next cycle reads it again.
            with db.transaction(self._conn):
                self._rows.write_entries(entries)
                self._bindings.refresh(events)

        self.files.remove(path)
        return len(entries)


class CountsFeed:
    """Each finished counts file adds to traffic_counts."""

    name = "counts"

    def __init__(self, conn: sqlite3.Connection, files: EventFiles, counter: TrafficCounter) -> None:
        self._conn = conn
        self.files = files
        self._counter = counter

    def consume(self, path: str) -> int:
        """The count lines read; they aren't Report rows."""
        lines = self.files.read(path)
        if lines is None:
            return 0

        # Devices first, outside the transaction, as for the events. A lock
        # error rolls the file's counts back and the next cycle reads it
        # again, so a file is never counted twice.
        tally = self._counter.tally(lines)
        if lines:
            with db.transaction(self._conn):
                tally.save(self._conn)

        self.files.remove(path)
        return len(lines)


class DnsReportSync:
    """One cycle: every finished events file becomes Report rows and binding
    refreshes, and every finished counts file adds to traffic_counts, each
    file deleted once written; then the retention deletes run if due."""

    def __init__(self, events: EventsFeed, counts: CountsFeed, pruner: RetentionPruner) -> None:
        self._events = events
        self._counts = counts
        self._pruner = pruner

    @classmethod
    def for_directory(
        cls, conn: sqlite3.Connection, directory: str, clock: Callable[[], float] = time.monotonic,
    ) -> DnsReportSync:
        """The sync of the plugin's files under `directory` (/config/dns)."""
        events = EventsFeed(
            conn, EventFiles(directory, clock=clock), ReportRowWriter(conn), BindingRefresher(conn),
        )
        counts = CountsFeed(
            conn, EventFiles(directory, dns_layout.COUNTS_DIR, CountLine.parse, clock), TrafficCounter(conn),
        )
        return cls(events, counts, RetentionPruner(conn))

    def run_once(self) -> int:
        """Returns the rows handed to write_access(). The pruning runs even when
        reading the events failed."""
        try:
            written = self._consume_all()
        except BaseException:
            # The pruning still runs; if it fails too, the cycle's own error is
            # the one raised, so the log names the real cause.
            try:
                self._pruner.run_if_due()
            except Exception:
                log.exception("the retention pass failed as well")
            raise
        self._pruner.run_if_due()
        return written

    def _consume_all(self) -> int:
        """The Report rows written; the count lines tallied aren't rows."""
        written = self._each(self._events)
        self._each(self._counts)
        return written

    @staticmethod
    def _each(feed: EventsFeed | CountsFeed) -> int:
        written = 0
        try:
            for path in feed.files.finished():
                try:
                    written += feed.consume(path)
                except sqlite3.OperationalError:
                    raise  # locked: this file and the ones after it wait, in order, for the next cycle
                except Exception:
                    # Left in place; the files after it still go through.
                    feed.files.put_off(path)
                    log.exception("DNS %s file %s failed; trying it again in %d minutes", feed.name,
                                  os.path.basename(path), FAILED_FILE_RETRY_SECONDS // 60)
        finally:
            feed.files.close()
        return written


class DnsReportLoop:
    """DnsReportSync.run_once() every `interval` seconds on its own daemon
    thread "dns-report-sync", with a DB connection opened on that thread
    (sqlite3 connections are single-thread). The first cycle runs one
    interval after start."""

    THREAD_NAME = "dns-report-sync"

    def __init__(
        self,
        interval: float = DEFAULT_INTERVAL_SECONDS,
        stop_event: threading.Event | None = None,
        directory: str = dns_layout.DEFAULT_DIR,
    ) -> None:
        if interval <= 0:
            raise ValueError(f"interval must be positive, got {interval}")
        if not directory:
            raise ValueError("DnsReportLoop needs a directory")
        self._interval = interval
        self._stop = stop_event or threading.Event()
        self._directory = directory
        self._conn: sqlite3.Connection | None = None
        self._sync: DnsReportSync | None = None
        self._started = False

    def start(self) -> threading.Thread:
        """Returns the started thread with the stop event attached as `thread.stop_event`. Once only:
        the thread owns the loop's connection."""
        if self._started:
            raise RuntimeError("a DnsReportLoop starts once")
        self._started = True
        thread = threading.Thread(target=self._run, name=self.THREAD_NAME, daemon=True)
        thread.stop_event = self._stop  # type: ignore[attr-defined]
        thread.start()
        return thread

    def _run(self) -> None:
        try:
            while not self._stop.wait(self._interval):
                self._cycle()
        finally:
            if self._conn is not None:
                self._conn.close()

    def _cycle(self) -> None:
        try:
            written = self._ready_sync().run_once()
            if written:
                log.debug("wrote %d Report row(s) from the DNS App's events", written)
        except sqlite3.OperationalError as exc:
            log.warning("DNS events' Report rows put off to the next cycle: %s", exc)
        except Exception:
            log.exception("unexpected error turning DNS events into Report rows -- continuing")

    def _ready_sync(self) -> DnsReportSync:
        """Built on the first cycle that can open the database; a failed start is tried again next cycle."""
        if self._sync is None:
            if self._conn is None:
                self._conn = db.get_conn()
            db.init_db_once(self._conn)
            self._sync = DnsReportSync.for_directory(self._conn, self._directory)
        return self._sync
