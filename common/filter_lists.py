#!/usr/bin/env python3
"""The household's filter lists (docs/features/filter-lists.md): the names and limits the dashboard
and the controller share, and the two files the controller compiles each enabled list into, next to
the category sets on the optigate_dns volume (/config/dns/sets):

    filterlist-<id>.hset    its plain names (common/hashed_set.py), flags exact, allow (an exception),
                            important and badfilter; an entry without the exact flag also covers the
                            subdomains
    filterlist-<id>.rules   every other rule, one per line after the header:
                                # optigate filter list rules v2 id=<id> version=<version>
                                <A|B><!?>\t<R|I|S|E>\t<value>[\t<key>=<value>]...
                            A an exception, B a block, ! $important; R a (?i) regex, I an answer address
                            (IPv4 or IPv6), S a name and its subdomains, E that name only; then the
                            rule's options (RULE_KEYS, in that order; badfilter has no value). A v1 file
                            (R and I lines, IPv4 only, no options) still reads.

Both files carry the same version, and policy.json names a list only when they do. Next to them the
controller keeps the list's text, with the line each rule came from, under the same version
(filterlist-<id>.source.gz, ListSource), for Settings -> Filtering -> Check a name.
SkipCounts is how a list's row stores the lines its compile skipped, by reason (filter_lists.skipped_by).
CustomRulesList is the household's own rules, the built-in list without an address.
"""
from __future__ import annotations

import gzip
import ipaddress
import json
import os
import re
import sqlite3
import threading
import zlib
from dataclasses import dataclass
from typing import Collection, Iterable, Mapping, TextIO

import db
import dns_layout
import hashed_set
from atomic_file import AtomicFile
from filterlist_parser import ADDRESS_KEYWORDS, RULE_KEYS, Addresses, Names, Rewrite

_CONTENTS = "filter lists"

# The dashboard's "Update now": the controller updates every list within a minute of a new value.
RUN_NOW_SETTING = "filter_lists_run_now_requested_at"

# How long a list's name and address may be (the API checks both).
NAME_MAX_LENGTH = 100
URL_MAX_LENGTH = 2000

# Check a name: the longest list text the controller keeps (a longer list keeps none), and the most lines it keeps
# for one set entry (a name listed more often keeps its first lines).
SOURCE_MAX_CHARS = 16 * 1024 * 1024
SOURCE_LINES_PER_ENTRY = 10

# Settings -> Filtering -> Filter lists, "Custom answers from": "own", only the lists without an address (the
# household's own, the default), or "all". policy.json carries it and the DNS App applies it.
REWRITE_SCOPE_SETTING = "filter_lists_rewrite_scope"
REWRITE_SCOPES = ("own", "all")

# Settings -> Filtering -> Custom rules: the name the household's own rules list gets (CustomRulesList).
CUSTOM_RULES_NAME = "Custom rules"

RULES_HEADER = "# optigate filter list rules v2 id={id} version={version}"
RULE_KINDS = ("R", "I", "S", "E")

_HEADER = re.compile(r"# optigate filter list rules v[12] id=(\d+) version=(\d+)")
_RULE_FLAGS = re.compile(r"([AB])(!?)")
_CLIENT_REF = re.compile(r"(?:device|person|group):[1-9][0-9]*")
_TYPE_NUMBER = re.compile(r"[1-9][0-9]{0,4}")
_MAX_TYPE = 65535
_BADFILTER = "badfilter"
_SEPARATORS = ("\t", "\r", "\n")
_FILE = re.compile(r"filterlist-(\d+)\.(?:hset|rules|source\.gz)(?:\.tmp)?")
_SOURCE_HEADER = re.compile(
    r"# optigate filter list source v1 id=(?P<id>\d+) version=(?P<version>\d+) "
    r"entries=(?P<entries>\d+) rules=(?P<rules>\d+) lines=(?P<lines>\d+)"
)
# The rules file's first rule is its line 2, after the header.
_FIRST_RULE_LINE = 2
# What reading a missing, damaged or cut-off kept text raises.
_SOURCE_ERRORS = (OSError, EOFError, ValueError, zlib.error)

# Held while a list's two files are written and while their versions are read, so the policy loop never
# reads one file's new version and the other's old one (both run in the controller process).
_FILES_LOCK = threading.Lock()


@dataclass(frozen=True)
class RuleLine:
    """One line of a .rules file after its header: an exception (`allow`) or a block, $important or not, of a
    kind in RULE_KINDS, with its options (`keys`, (key, value) in RULE_KEYS order). It refuses at construction
    every line the plugin would refuse, so a bad line never reaches a file."""

    allow: bool
    important: bool
    kind: str
    value: str
    keys: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in RULE_KINDS:
            raise ValueError(f"unknown rule kind {self.kind!r}")
        if not self._value_fits():
            raise ValueError(f"not a {self.kind} rule value: {self.value!r}")
        RuleKeys(self.kind, self.allow, self.keys).check()

    def _value_fits(self) -> bool:
        if self.kind == "R":
            return self.value.startswith("(?i)") and not any(c in self.value for c in _SEPARATORS)
        if self.kind == "I":
            return Addresses.text(self.value) == self.value
        return Names.is_name(self.value)

    @property
    def text(self) -> str:
        fields = [f"{'A' if self.allow else 'B'}{'!' if self.important else ''}", self.kind, self.value]
        fields.extend(key if key == _BADFILTER else f"{key}={value}" for key, value in self.keys)
        return "\t".join(fields)

    @classmethod
    def parse(cls, text: str) -> RuleLine:
        fields = text.split("\t")
        flags = _RULE_FLAGS.fullmatch(fields[0])
        if flags is None or len(fields) < 3 or not fields[2]:
            raise ValueError(f"not a filter-list rule line: {text!r}")
        keys = tuple(cls._key(field, text) for field in fields[3:])
        return cls(flags.group(1) == "A", flags.group(2) == "!", fields[1], fields[2], keys)

    @staticmethod
    def _key(field: str, text: str) -> tuple[str, str]:
        if field == _BADFILTER:
            return field, ""
        key, equals, value = field.partition("=")
        if not equals:
            raise ValueError(f"not a key=value field in {text!r}")
        return key, value


class RuleKeys:
    """A rules-file line's options checked as the plugin reads them: known keys, in RULE_KEYS order, each once,
    every value in its one canonical form (common/filterlist_parser.py writes them)."""

    def __init__(self, kind: str, allow: bool, keys: tuple[tuple[str, str], ...]) -> None:
        self._kind = kind
        self._allow = allow
        self._keys = keys

    def check(self) -> None:
        order = [RULE_KEYS.index(key) if key in RULE_KEYS else -1 for key, _ in self._keys]
        if -1 in order or order != sorted(set(order)):
            raise ValueError(f"keys unknown, repeated or out of order: {self._keys!r}")

        names = {key for key, _ in self._keys}
        if {"ipaddress", "rewrite"} <= names:
            raise ValueError("a line takes ipaddress or rewrite, not both")
        if self._kind == "I" and names & {"denyallow", "to", "ipaddress", "rewrite"}:
            raise ValueError(f"an answer-address line takes none of {sorted(names)!r}")

        for key, value in self._keys:
            if not self._fits(key, value):
                raise ValueError(f"not a canonical {key} value: {value!r}")

    def _fits(self, key: str, value: str) -> bool:
        if key == "dnstype":
            return self._dnstype(value)
        if key in ("denyallow", "to"):
            return bool(value) and Names.joined(value.split("|")) == value
        if key == "client":
            return self._client(value)
        if key == "ipaddress":
            return value in ADDRESS_KEYWORDS or Addresses.text(value) == value
        if key == "rewrite":
            return Rewrite.canonical(value, self._allow) == value
        return value == ""

    @staticmethod
    def _dnstype(value: str) -> bool:
        items = value.split("|")
        excluded = all(item.startswith("~") for item in items)
        numbers = [item.removeprefix("~") if excluded else item for item in items]
        if not all(_TYPE_NUMBER.fullmatch(number) and int(number) <= _MAX_TYPE for number in numbers):
            return False
        values = [int(number) for number in numbers]
        return values == sorted(set(values))

    @classmethod
    def _client(cls, value: str) -> bool:
        items = value.split("|")
        included = [item for item in items if not item.startswith("~")]
        excluded = [item[1:] for item in items if item.startswith("~")]
        if items != [*included, *(f"~{item}" for item in excluded)]:
            return False
        if included != sorted(set(included)) or excluded != sorted(set(excluded)):
            return False
        return all(cls._client_item(item) for item in included + excluded)

    @staticmethod
    def _client_item(item: str) -> bool:
        return bool(_CLIENT_REF.fullmatch(item)) or Addresses.text(item) == item or Addresses.network(item) == item


@dataclass(frozen=True)
class RuleOrigins:
    """Where a compiled list's rules came from, by line of the list's text (from 1): each set entry's lines as
    (name, flags, lines), sorted, and each rules-file line's line, in the file's order."""

    entries: tuple[tuple[str, int, tuple[int, ...]], ...] = ()
    rules: tuple[int, ...] = ()


class ListSource:
    """What the controller keeps of a list for Check a name: its text as compiled (line N is the parser's line N)
    and its RuleOrigins, gzip-compressed under the list's version:

        # optigate filter list source v1 id=<id> version=<version> entries=<e> rules=<r> lines=<n>
        <name>\t<flags>\t<line>[,<line>]...     e lines: the set entries
        <rules-file line>\t<line>                r lines: the rules file's lines, from its line 2
        <line of the text>                       n lines: the text
    """

    def __init__(self, text: str, origins: RuleOrigins) -> None:
        self._lines = text.splitlines()
        self._origins = origins

    @property
    def size(self) -> int:
        """The text's length in characters, line ends included."""
        return sum(len(line) + 1 for line in self._lines)

    def compressed(self, list_id: int, version: int) -> bytes:
        header = (
            f"# optigate filter list source v1 id={list_id} version={version} entries={len(self._origins.entries)} "
            f"rules={len(self._origins.rules)} lines={len(self._lines)}"
        )
        entries = (f"{name}\t{flags}\t{','.join(map(str, lines))}" for name, flags, lines in self._origins.entries)
        rules = (f"{number}\t{line}" for number, line in enumerate(self._origins.rules, _FIRST_RULE_LINE))
        body = "".join(f"{line}\n" for line in (header, *entries, *rules, *self._lines))
        return gzip.compress(body.encode("utf-8"), mtime=0)


@dataclass(frozen=True)
class SourceLines:
    """What a list's kept text says about some of its compiled rules: for each set entry asked for, by (name, flags),
    the numbers of the lines it came from; for each rules-file line asked for, its line's number; and those lines."""

    entries: Mapping[tuple[str, int], tuple[int, ...]]
    rules: Mapping[int, int]
    text: Mapping[int, str]

    @classmethod
    def find(
        cls, path: str, list_id: int, version: int, entries: Collection[tuple[str, int]], rules: Collection[int],
    ) -> SourceLines | None:
        """One pass over the kept text at `path`; None when there is none, it is another list's or another
        version's, or it is damaged."""
        try:
            with cls._open(path) as f:
                return cls._read(f, list_id, version, set(entries), set(rules))
        except _SOURCE_ERRORS:
            return None

    @classmethod
    def version_of(cls, path: str, list_id: int) -> int | None:
        """The version the kept text at `path` carries; None when there is none, it is another list's, or its
        header is damaged."""
        try:
            with cls._open(path) as f:
                header = cls._header(f, list_id)
        except _SOURCE_ERRORS:
            return None
        return None if header is None else int(header["version"])

    @staticmethod
    def _open(path: str) -> TextIO:
        return gzip.open(path, "rt", encoding="utf-8", newline="\n")

    @staticmethod
    def _header(f: TextIO, list_id: int) -> re.Match[str] | None:
        header = _SOURCE_HEADER.fullmatch(f.readline().rstrip("\n"))
        return header if header is not None and int(header["id"]) == list_id else None

    @classmethod
    def _read(
        cls, f: TextIO, list_id: int, version: int, wanted_entries: set[tuple[str, int]], wanted_rules: set[int],
    ) -> SourceLines | None:
        header = cls._header(f, list_id)
        if header is None or int(header["version"]) != version:
            return None

        entries: dict[tuple[str, int], tuple[int, ...]] = {}
        for _ in range(int(header["entries"])):
            name, flags, numbers = f.readline().rstrip("\n").split("\t")
            if (name, int(flags)) in wanted_entries:
                entries[(name, int(flags))] = tuple(int(number) for number in numbers.split(","))

        rules: dict[int, int] = {}
        for _ in range(int(header["rules"])):
            number, line = f.readline().rstrip("\n").split("\t")
            if int(number) in wanted_rules:
                rules[int(number)] = int(line)

        wanted = {*rules.values(), *(number for numbers in entries.values() for number in numbers)}
        text: dict[int, str] = {}
        for number in range(1, int(header["lines"]) + 1):
            if len(text) == len(wanted):
                break
            line = f.readline()
            if not line:
                raise ValueError("the kept text ends before its line count")
            if number in wanted:
                text[number] = line.rstrip("\n")
        return cls(entries, rules, text)


class SkipCounts:
    """A list's skipped rules by reason (filterlist_parser.SKIP_REASONS) as its row stores them in
    skipped_by: a JSON object of reason -> count, reasons in alphabetical order, no zero counts."""

    def __init__(self, counts: Mapping[str, int]) -> None:
        for reason, count in counts.items():
            if not isinstance(reason, str) or type(count) is not int or count < 0:
                raise ValueError(f"not a reason and its count: {reason!r}: {count!r}")
        self._counts = {reason: counts[reason] for reason in sorted(counts) if counts[reason]}

    @classmethod
    def read(cls, text: str | None) -> SkipCounts:
        """A row's counts; none when the value isn't such an object (a hand-edited backup, say)."""
        try:
            return cls(json.loads(text or "{}"))
        except (ValueError, TypeError, AttributeError):
            return cls({})

    @property
    def text(self) -> str:
        return json.dumps(self._counts)

    @property
    def total(self) -> int:
        return sum(self._counts.values())

    def as_dict(self) -> dict[str, int]:
        return dict(self._counts)


class RewriteScope:
    """Whose custom answers apply (REWRITE_SCOPE_SETTING): "own" unless "all" is stored."""

    @staticmethod
    def load(conn: sqlite3.Connection) -> str:
        value = db.get_setting(conn, REWRITE_SCOPE_SETTING)
        return value if value in REWRITE_SCOPES else REWRITE_SCOPES[0]


class CustomRulesList:
    """The household's own rules: the built-in filter list without an address (builtin = 1, url NULL; the
    first such row by id). It can be turned off, never removed. The seed makes sure it exists, and so does
    a restore, because a backup taken before it existed replaces the filter lists without it."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def id(self) -> int | None:
        # Read by index, so any row_factory will do.
        row = self._conn.execute(
            "SELECT id FROM filter_lists WHERE builtin = 1 AND url IS NULL ORDER BY id LIMIT 1"
        ).fetchone()
        return None if row is None else row[0]

    def ensure(self, now: str) -> int:
        """The list's id, after adding it, empty and turned on, when it is missing: named CUSTOM_RULES_NAME,
        or "Custom rules (2)", "(3)", ... when a list the admin added already has that name."""
        found = self.id()
        if found is not None:
            return found

        taken = {row[0] for row in self._conn.execute("SELECT name FROM filter_lists")}
        name, number = CUSTOM_RULES_NAME, 1
        while name in taken:
            number += 1
            name = f"{CUSTOM_RULES_NAME} ({number})"
        return self._conn.execute(
            "INSERT INTO filter_lists (name, rules_text, builtin, created_at) VALUES (?, '', 1, ?)", (name, now),
        ).lastrowid


class FilterListFiles:
    """The compiled files of the household's filter lists in one policy directory (<directory>/sets):
    each list's set and rules file, written together under one version and read back by version, and
    the text the list was compiled from (ListSource), kept under the same version."""

    def __init__(self, directory: str) -> None:
        if not directory:
            raise ValueError("FilterListFiles needs a directory")
        self._directory = os.path.join(directory, dns_layout.SETS_DIR)
        self._policy_path = os.path.join(directory, dns_layout.POLICY_FILE)

    def set_path(self, list_id: int) -> str:
        return os.path.join(self._directory, f"filterlist-{list_id}.hset")

    def rules_path(self, list_id: int) -> str:
        return os.path.join(self._directory, f"filterlist-{list_id}.rules")

    def source_path(self, list_id: int) -> str:
        return os.path.join(self._directory, f"filterlist-{list_id}.source.gz")

    def write(self, list_id: int, version: int, entries: Iterable[int], rules: Iterable[RuleLine]) -> int:
        """Both files under `version`, the set first, each replaced atomically with mode 0644; returns
        the set's entry count."""
        entries = list(entries)
        lines = [RULES_HEADER.format(id=list_id, version=version), *(rule.text for rule in rules)]
        os.makedirs(self._directory, mode=0o755, exist_ok=True)
        AtomicFile.refuse_linked_directory(self._directory, _CONTENTS)
        with _FILES_LOCK:
            count = hashed_set.HashedSetWriter(self.set_path(list_id)).write(version, entries)
            AtomicFile(self.rules_path(list_id)).write_lines(lines)
        return count

    def write_source(self, list_id: int, version: int, source: ListSource) -> bool:
        """Keeps the list's text under `version`, replaced atomically with mode 0644; False, and no file, for a
        text longer than SOURCE_MAX_CHARS."""
        os.makedirs(self._directory, mode=0o755, exist_ok=True)
        AtomicFile.refuse_linked_directory(self._directory, _CONTENTS)
        if source.size > SOURCE_MAX_CHARS:
            self._remove(self.source_path(list_id))
            return False
        AtomicFile(self.source_path(list_id)).write_bytes(source.compressed(list_id, version))
        return True

    def source_version(self, list_id: int) -> int | None:
        """The version the kept text carries (SourceLines.version_of)."""
        return SourceLines.version_of(self.source_path(list_id), list_id)

    def source_lines(
        self, list_id: int, version: int, entries: Collection[tuple[str, int]], rules: Collection[int],
    ) -> SourceLines | None:
        """The kept text's lines for these set entries and rules-file lines (SourceLines.find)."""
        return SourceLines.find(self.source_path(list_id), list_id, version, entries, rules)

    def version(self, list_id: int) -> int | None:
        """The version both files carry; None when either is missing or damaged, or they differ."""
        with _FILES_LOCK:
            set_version = hashed_set.SetFileHeader(self.set_path(list_id)).version()
            rules_version = self._rules_version(list_id)
        if set_version is None or set_version != rules_version:
            return None
        return set_version

    def rules(self, list_id: int) -> list[RuleLine]:
        """The rules file's lines after its header; ValueError for a file that isn't this list's."""
        with open(self.rules_path(list_id), encoding="utf-8") as f:
            lines = f.read().splitlines()

        if not lines or self._header_version(lines[0], list_id) is None:
            raise ValueError(f"{self.rules_path(list_id)} isn't filter list {list_id}'s rules file")
        return [RuleLine.parse(line) for line in lines[1:]]

    def list_ids(self) -> set[int]:
        """Every list with a file here, temp files a crash left included."""
        try:
            names = os.listdir(self._directory)
        except FileNotFoundError:
            return set()
        return {int(match.group(1)) for match in map(_FILE.fullmatch, names) if match}

    def named_by_policy(self) -> set[int]:
        """The lists policy.json in this directory names now: the DNS server may still load their files. Empty
        when there is no readable policy."""
        try:
            with open(self._policy_path, encoding="utf-8") as f:
                entries = json.load(f).get("filter_lists") or []
            return {int(entry["id"]) for entry in entries}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return set()

    def remove(self, list_id: int) -> None:
        """Deletes the list's two files, its kept text and their temp files."""
        AtomicFile.refuse_linked_directory(self._directory, _CONTENTS)
        for path in (self.set_path(list_id), self.rules_path(list_id), self.source_path(list_id)):
            self._remove(path)

    @staticmethod
    def _remove(path: str) -> None:
        for candidate in (path, f"{path}.tmp"):
            try:
                os.remove(candidate)
            except FileNotFoundError:
                pass

    def _rules_version(self, list_id: int) -> int | None:
        try:
            with open(self.rules_path(list_id), encoding="utf-8") as f:
                header = f.readline().rstrip("\r\n")
        except (OSError, UnicodeDecodeError):
            return None
        return self._header_version(header, list_id)

    @staticmethod
    def _header_version(header: str, list_id: int) -> int | None:
        match = _HEADER.fullmatch(header)
        if match is None or int(match.group(1)) != list_id:
            return None
        return int(match.group(2))
