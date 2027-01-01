#!/usr/bin/env python3
"""Technitium versions (docs/server/technitium.md, "Technitium versions"):
the Technitium releases OptiGate can run, and the switches the dashboard
asks for.

VersionCatalog reads Technitium's release tags from GitHub once a day and
after the dashboard's "Check for versions": DnsServer's vX.Y.Z paired with
TechnitiumLibrary's dns-server-vX.Y.Z, from technitium/versions.json's floor
up, merged with the checksums and commits OptiGate already knows.

run_loop() runs both: the switches (controller/technitium_switch.py) every
few seconds, and the release check when no switch is running.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import category_fetch
import db
import dns_versions
from dns_versions import SHA256, Version
from periodic import PeriodicTask
from technitium_client import TechnitiumClient
from technitium_switch import PostSwitchCheck, VersionEvents, VersionsVolume, VersionSwitcher

log = logging.getLogger("controller.technitium_versions")

_CHECK_ERROR_MAX_CHARS = 300

# Where compose mounts optigate_technitium_versions (--technitium-versions-dir).
DEFAULT_DIR = "/opt/technitium/versions"
TICK_SECONDS = 5.0

# technitium/versions.json: next to this module in the controller image
# (controller/Dockerfile), under technitium/ in a checkout.
KNOWN_RELEASES_PATHS = (
    Path(__file__).with_name("technitium_versions.json"),
    Path(__file__).resolve().parent.parent / "technitium" / "versions.json",
)

_SERVER_TAG = re.compile(r"v(\d+\.\d+\.\d+)")
_SHA1 = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class KnownRelease:
    """One release technitium/versions.json vouches for."""

    version: Version
    archive_sha256: str
    server_commit: str
    library_commit: str

    def __post_init__(self) -> None:
        if not SHA256.fullmatch(self.archive_sha256):
            raise ValueError(f"{self.version}: archive_sha256 isn't 64 lowercase hex characters")
        for commit in (self.server_commit, self.library_commit):
            if not _SHA1.fullmatch(commit):
                raise ValueError(f"{self.version}: {commit!r} isn't a 40-hex commit")


class KnownReleases:
    """technitium/versions.json: the version technitium/Dockerfile bundles, the
    oldest one OptiGate offers (the floor), and the releases it vouches for."""

    def __init__(self, bundled: Version, floor: Version, releases: tuple[KnownRelease, ...]) -> None:
        if bundled < floor:
            raise ValueError(f"the bundled {bundled} is older than the floor {floor}")
        if any(release.version < floor for release in releases):
            raise ValueError(f"a known release is older than the floor {floor}")
        self._bundled = bundled
        self._floor = floor
        self._releases = {release.version: release for release in releases}

    @classmethod
    def load(cls, path: str | os.PathLike | None = None) -> KnownReleases:
        if path is None:
            path = next((candidate for candidate in KNOWN_RELEASES_PATHS if candidate.is_file()), KNOWN_RELEASES_PATHS[0])
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        releases = tuple(
            KnownRelease(cls._version(item.get("version")), item.get("archive_sha256", ""),
                         item.get("server_commit", ""), item.get("library_commit", ""))
            for item in data.get("releases", [])
        )
        return cls(cls._version(data.get("bundled")), cls._version(data.get("floor")), releases)

    @property
    def bundled(self) -> Version:
        return self._bundled

    @property
    def floor(self) -> Version:
        return self._floor

    def get(self, version: Version) -> KnownRelease | None:
        return self._releases.get(version)

    def versions(self) -> list[Version]:
        return sorted(self._releases)

    @staticmethod
    def _version(text: object) -> Version:
        version = Version.parse(text)
        if version is None:
            raise ValueError(f"{text!r} isn't a Technitium version")
        return version


class TagSource:
    """The tags of one of Technitium's GitHub repositories, read through
    category_fetch's fetch rules: public-only redirects (internal #102), a 20 s
    timeout and a size cap. At most MAX_PAGES pages of PER_PAGE tags."""

    URL = "https://api.github.com/repos/TechnitiumSoftware/{repo}/tags?per_page={per_page}&page={page}"
    PER_PAGE = 100
    MAX_PAGES = 10

    def __init__(self, fetch: Callable[[str], str] | None = None) -> None:
        self._fetch = fetch if fetch is not None else category_fetch._fetch

    def tags(self, repo: str) -> dict[str, str]:
        """{tag name: commit SHA}. Raises category_fetch.CategoryFetchError."""
        found: dict[str, str] = {}
        for page in range(1, self.MAX_PAGES + 1):
            items = self._page(repo, page)
            for item in items:
                tag = self._tag(item)
                if tag is not None:
                    found[tag[0]] = tag[1]
            if len(items) < self.PER_PAGE:
                break
        return found

    def _page(self, repo: str, page: int) -> list:
        url = self.URL.format(repo=repo, per_page=self.PER_PAGE, page=page)
        try:
            items = json.loads(self._fetch(url))
        except ValueError as exc:
            raise category_fetch.CategoryFetchError(f"{url} didn't answer JSON") from exc
        if not isinstance(items, list):
            raise category_fetch.CategoryFetchError(f"{url} didn't answer a list of tags")
        return items

    @staticmethod
    def _tag(item: object) -> tuple[str, str] | None:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return None
        commit = item.get("commit")
        sha = commit.get("sha") if isinstance(commit, dict) else None
        if not isinstance(sha, str) or not _SHA1.fullmatch(sha):
            return None
        return item["name"], sha


class VersionCatalog:
    """The releases the dashboard offers (dns_versions.CATALOG_SETTING): every
    DnsServer tag vX.Y.Z from the floor up that has its TechnitiumLibrary tag
    dns-server-vX.Y.Z, plus every known release, newest first. A known release
    whose tags now name other commits stays listed, marked "tag_moved", and
    can't be chosen. A failed check keeps the last list and stores why in
    CHECK_ERROR_SETTING."""

    SERVER_REPO = "DnsServer"
    LIBRARY_REPO = "TechnitiumLibrary"

    def __init__(self, conn: sqlite3.Connection, source: TagSource, known: KnownReleases) -> None:
        self._conn = conn
        self._source = source
        self._known = known

    def ensure(self) -> None:
        """At start, without a GitHub call: the stored list, with the releases
        this OptiGate knows (an update may have added one) merged in."""
        stored = dns_versions.CATALOG.load(self._conn)
        entries: dict[Version, dict] = {}
        for entry in stored.get("versions", []) if isinstance(stored, dict) else []:
            version = Version.parse(entry.get("version")) if isinstance(entry, dict) else None
            if version is not None and version >= self._known.floor and version not in self._known.versions():
                entries[version] = entry
        for version in self._known.versions():
            moved = any(
                isinstance(entry, dict) and entry.get("version") == str(version) and entry.get("problem") == "tag_moved"
                for entry in (stored.get("versions", []) if isinstance(stored, dict) else [])
            )
            entries[version] = self._known_entry(version, moved)
        self._store(entries)

    def refresh(self) -> bool:
        """One check of GitHub's tags; False when it failed."""
        try:
            servers = self._source.tags(self.SERVER_REPO)
            libraries = self._source.tags(self.LIBRARY_REPO)
        except category_fetch.CategoryFetchError as exc:
            log.warning("checking Technitium's releases failed: %s", exc)
            db.set_setting(self._conn, dns_versions.CHECK_ERROR_SETTING, str(exc)[:_CHECK_ERROR_MAX_CHARS])
            return False

        entries = {}
        for version, commits in self._paired(servers, libraries).items():
            known = self._known.get(version)
            if known is None:
                entries[version] = self._tag_entry(version, commits)
            else:
                moved = commits != (known.server_commit, known.library_commit)
                entries[version] = self._known_entry(version, moved)
        for version in self._known.versions():
            entries.setdefault(version, self._known_entry(version, False))
        self._store(entries)
        db.set_setting(self._conn, dns_versions.CHECKED_AT_SETTING, db.now_iso())
        db.set_setting(self._conn, dns_versions.CHECK_ERROR_SETTING, "")
        return True

    def _paired(self, servers: dict[str, str], libraries: dict[str, str]) -> dict[Version, tuple[str, str]]:
        paired = {}
        for tag, server_commit in servers.items():
            match = _SERVER_TAG.fullmatch(tag)
            version = Version.parse(match.group(1)) if match else None
            if version is None or version < self._known.floor:
                continue
            library_commit = libraries.get(f"dns-server-v{version}")
            if library_commit is not None:
                paired[version] = (server_commit, library_commit)
        return paired

    @staticmethod
    def _tag_entry(version: Version, commits: tuple[str, str]) -> dict:
        return {"version": str(version), "server_commit": commits[0], "library_commit": commits[1],
                "archive_sha256": None, "known": False, "problem": None}

    def _known_entry(self, version: Version, moved: bool) -> dict:
        known = self._known.get(version)
        return {"version": str(version), "server_commit": known.server_commit, "library_commit": known.library_commit,
                "archive_sha256": known.archive_sha256, "known": True, "problem": "tag_moved" if moved else None}

    def _store(self, entries: dict[Version, dict]) -> None:
        dns_versions.CATALOG.save(self._conn, {
            "bundled": str(self._known.bundled),
            "floor": str(self._known.floor),
            "versions": [entries[version] for version in sorted(entries, reverse=True)],
        })


class CatalogSchedule:
    """When to read GitHub's tags: a day after the last good check (an hour
    after a failed one: GitHub allows 60 requests an hour without a token),
    and at once after each new "Check for versions". The request stored at
    start counts as seen, as filter_lists_sync's "Update now" does."""

    INTERVAL_SECONDS = 86400.0
    RETRY_SECONDS = 3600.0

    def __init__(self, conn: sqlite3.Connection, clock: Callable[[], float] = time.time) -> None:
        self._conn = conn
        self._clock = clock
        self._seen = self._requested()
        self._last_attempt: float | None = None

    def due(self) -> bool:
        if self._requested() != self._seen:
            return True
        now = self._clock()
        if self._last_attempt is not None and now - self._last_attempt < self.RETRY_SECONDS:
            return False
        checked = self._checked_at()
        return checked is None or now - checked >= self.INTERVAL_SECONDS

    def ran(self) -> None:
        self._seen = self._requested()
        self._last_attempt = self._clock()

    def _requested(self) -> str:
        return db.get_setting(self._conn, dns_versions.CHECK_REQUESTED_SETTING, "") or ""

    def _checked_at(self) -> float | None:
        text = db.get_setting(self._conn, dns_versions.CHECKED_AT_SETTING) or ""
        try:
            return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None


def run_loop(
    versions_dir: str,
    client: TechnitiumClient,
    dns_port: int,
    api_port: int,
    dns_dir: str,
    on_error: Callable[[Exception], None] | None = None,
    on_success: Callable[[], None] | None = None,
) -> PeriodicTask:
    """VersionSwitcher.tick() every TICK_SECONDS on its own thread and DB
    connection, and VersionCatalog.refresh() whenever CatalogSchedule says so
    and no switch is running (a slow GitHub must not hold up a switch)."""
    def build(conn: sqlite3.Connection) -> _VersionsLoop:
        catalog = VersionCatalog(conn, TagSource(), KnownReleases.load())
        catalog.ensure()
        switcher = VersionSwitcher(
            conn, VersionsVolume(versions_dir), PostSwitchCheck(conn, client, dns_port, api_port, dns_dir),
            VersionEvents(conn),
        )
        return _VersionsLoop(catalog, CatalogSchedule(conn), switcher)

    return PeriodicTask.with_built(
        TICK_SECONDS, build, lambda loop: loop.tick(),
        thread_name="technitium-versions", on_error=on_error, on_success=on_success,
    )


@dataclass(frozen=True)
class _VersionsLoop:
    """What run_loop() keeps across ticks."""

    catalog: VersionCatalog
    schedule: CatalogSchedule
    switcher: VersionSwitcher

    def tick(self) -> None:
        self.switcher.tick()
        if not self.switcher.busy() and self.schedule.due():
            self.catalog.refresh()
            self.schedule.ran()
