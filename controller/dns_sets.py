#!/usr/bin/env python3
"""Category lists for the OptiGate DNS App (docs/backend/dns-plugin.md, "Category sets"): every
category policy.json names gets sets/category-<id>.hset on the optigate_dns volume, a sorted file of
hashed plain-domain entries the plugin memory-maps (common/hashed_set.py). Entries that aren't plain
domains go into policy.json's `regex` list. A file is rewritten only when the category's
domains_version differs from its header, and policy.json names the header's version, so the plugin
never pairs a policy with an older list.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from dataclasses import dataclass

import dns_layout
import dns_rules
import hashed_set
import matching
from atomic_file import AtomicFile

log = logging.getLogger("controller.dns_sets")

_CONTENTS = "category sets"

_SET_FILE = re.compile(r"category-(\d+)\.hset(?:\.tmp)?")


class CategoryEntries:
    """One category's entries at one domains_version, minus the rows a category_overrides row names
    (compared without backslashes): plain domains stored in lower case as
    hashed-set entries (flags 0: the name and its subdomains), every other entry as its (?i) regex body
    (dns_rules.Match.set_name())."""

    def __init__(self, version: int, set_entries: list[int], regex: tuple[str, ...]) -> None:
        self._version = version
        self._set_entries = set_entries
        self._regex = regex

    @classmethod
    def read(cls, conn: sqlite3.Connection, category_id: int) -> CategoryEntries | None:
        """None when the category is gone. The version and the rows are read in one transaction, so the
        version describes exactly the rows read: its own read transaction, or the caller's when one is
        open (which it then leaves open)."""
        own = not conn.in_transaction
        if own:
            conn.execute("BEGIN")
        try:
            row = conn.execute("SELECT domains_version FROM categories WHERE id = ?", (category_id,)).fetchone()
            if row is None:
                return None

            overrides = {
                matching.normalize_domain_pattern(override["pattern"])
                for override in conn.execute(
                    "SELECT pattern FROM category_overrides WHERE category_id = ?", (category_id,)
                )
            }

            set_entries: list[int] = []
            regex: set[str] = set()
            for entry in conn.execute("SELECT pattern FROM category_domains WHERE category_id = ?", (category_id,)):
                pattern = entry["pattern"]
                # A restored blank row matches nothing; as a regex it would refuse the whole policy (internal #463).
                if not pattern:
                    continue
                if overrides and matching.normalize_domain_pattern(pattern) in overrides:
                    continue

                name = dns_rules.Match.set_name(pattern)
                if name is None:
                    regex.add(f"(?i){matching.domain_suffix_regex_body(pattern)}")
                else:
                    set_entries.append(hashed_set.SetEntry(name).value)

            return cls(row["domains_version"], set_entries, tuple(sorted(regex)))
        finally:
            if own:
                conn.execute("COMMIT")

    @property
    def version(self) -> int:
        return self._version

    @property
    def set_entries(self) -> list[int]:
        return self._set_entries

    @property
    def regex(self) -> tuple[str, ...]:
        return self._regex


@dataclass(frozen=True)
class CategoryExport:
    """What policy.json names for one exported category: its set file's version and its regex entries."""

    category_id: int
    version: int
    regex: tuple[str, ...]


class CategorySetExporter:
    """Keeps sets/category-<id>.hset current for each category a policy names, and deletes the files
    of categories it no longer names. It outlives one cycle: an unchanged category costs one version
    query and one header read instead of a scan of its rows (Adult has about 950,000)."""

    def __init__(self, directory: str) -> None:
        if not directory:
            raise ValueError("CategorySetExporter needs a directory")
        self._directory = os.path.join(directory, dns_layout.SETS_DIR)
        self._exported: dict[int, CategoryExport] = {}

    def export(self, conn: sqlite3.Connection, category_id: int) -> CategoryExport | None:
        """The category's list as the policy will name it, its file written first when missing,
        damaged or older; None when the category no longer exists."""
        path = self._path(category_id)
        known = self._exported.get(category_id)
        row = conn.execute("SELECT domains_version FROM categories WHERE id = ?", (category_id,)).fetchone()
        if known is not None and row is not None and row["domains_version"] == known.version:
            if hashed_set.SetFileHeader(path).version() == known.version:
                return known

        started = time.monotonic()
        entries = CategoryEntries.read(conn, category_id)
        if entries is None:
            self._exported.pop(category_id, None)
            return None

        if hashed_set.SetFileHeader(path).version() != entries.version:
            os.makedirs(self._directory, mode=0o755, exist_ok=True)
            AtomicFile.refuse_linked_directory(self._directory, _CONTENTS)
            names = hashed_set.HashedSetWriter(path).write(entries.version, entries.set_entries)
            log.info(
                "category %d set written: %d names, version %d, %.1f s",
                category_id, names, entries.version, time.monotonic() - started,
            )

        export = CategoryExport(category_id, entries.version, entries.regex)
        self._exported[category_id] = export
        return export

    def remove_unreferenced(self, keep: set[int]) -> None:
        """Deletes the set files (and temp files a crash left) of every category not in `keep`."""
        if not os.path.lexists(self._directory):
            return
        AtomicFile.refuse_linked_directory(self._directory, _CONTENTS)
        names = os.listdir(self._directory)

        for name in names:
            match = _SET_FILE.fullmatch(name)
            if match and int(match.group(1)) not in keep:
                try:
                    os.remove(os.path.join(self._directory, name))
                except FileNotFoundError:
                    pass

        for category_id in set(self._exported) - keep:
            del self._exported[category_id]

    def _path(self, category_id: int) -> str:
        return os.path.join(self._directory, f"category-{category_id}.hset")
