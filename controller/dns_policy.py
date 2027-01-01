#!/usr/bin/env python3
"""policy.json for the OptiGate DNS App (schema 1, docs/features/dns-filtering.md, "The policy
file"): the controller compiles the structured rules from controller/dns_rules.py into one document,
writes it to the optigate_dns volume when it changed, and records its version in the
dns_policy_version setting. Category lists go next to it as hashed set files (controller/dns_sets.py),
written before the policy that names them. The household's filter lists are compiled next to them by
controller/filter_lists_sync.py; the policy names a list only when both its files carry one version. The plugin reloads the file within a second and swaps it in whole.

Nothing here decides who may use what; the rule sources in dns_rules.py do.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from typing import Callable

import db
import dns_layout
import dns_protections
import dns_resolver
import dns_rules
import dns_sets
import policy_snapshot
import safesearch_table
from atomic_file import AtomicFile
from dns_local_names import LocalName
from client_refs import ClientRefAddresses
from filter_lists import FilterListFiles, RewriteScope
from periodic import PeriodicTask

log = logging.getLogger("controller.dns_policy")

SCHEMA_VERSION = 1


class PolicyCompiler:
    """Schema-1 policy documents for the household, one per compile(now). With `sets`, each category
    the policy names has its set file brought up to date before compile() returns, and the policy
    names that file's version; with `filter_lists`, an enabled filter list is named only when both its
    compiled files carry one version, and the policy names that one. Without them, versions come from
    the database and no file is read or written (tests, the contract fixture)."""

    def __init__(
        self, conn: sqlite3.Connection, block_page_ip: str | None,
        sets: dns_sets.CategorySetExporter | None = None, filter_lists: FilterListFiles | None = None,
    ) -> None:
        if block_page_ip is not None:
            ipaddress.IPv4Address(block_page_ip)
        self._conn = conn
        self._block_page_ip = block_page_ip
        self._sets = sets
        self._filter_list_files = filter_lists
        self._category_sizes = dns_rules.CategorySizes()

    def compile(self, now: datetime, generated_at: str | None = None) -> dict:
        """The policy as the household is at `now`; `generated_at` defaults to the current time."""
        if now.tzinfo is None:
            raise ValueError("PolicyCompiler needs an aware `now`")

        devices = dns_rules.EligibleDevices.load(self._conn)
        policy = policy_snapshot.SHARED.get(self._conn)
        # Counted once for the rules and the categories; a long-lived compiler counts only the
        # categories whose entries changed since its last compile.
        sizes = self._category_sizes.load(self._conn)
        applicability = dns_rules.CategoryApplicability(self._conn, devices, now, policy)
        body = {
            "schema": SCHEMA_VERSION,
            "block_page_ip": self._block_page_ip,
            "devices": devices.addresses(),
            "rules": [rule.to_json() for rule in self._rules(devices, sizes, applicability, now, policy)],
            "categories": self._categories(devices, sizes, applicability, now),
            "filter_lists": self._filter_lists(),
            "rewrite_scope": RewriteScope.load(self._conn),
            "client_refs": ClientRefAddresses.load(self._conn, devices.rows).to_json(),
            "safesearch": self._safesearch(devices),
            "local_names": self._local_names(),
            "protections": self._protections(),
            "backup_resolver": list(dns_resolver.BackupResolver.load(self._conn).servers),
        }
        return {**body, "version": self.version_of(body), "generated_at": generated_at or db.now_iso()}

    @staticmethod
    def version_of(body: dict) -> str:
        """SHA-256 of the canonical body: everything but `version` and `generated_at`."""
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _rules(
        self, devices: dns_rules.EligibleDevices, sizes: dict[int, int], applicability: dns_rules.CategoryApplicability,
        now: datetime, policy: policy_snapshot.PolicySnapshot,
    ) -> list[dns_rules.PolicyRule]:
        # Held devices first: this answers every name with the box, so no other rule may decide for those
        # devices. Then a fixed source order (the order the rules had before the move from AdGuard), with
        # the native frees right after the bump and splice denies (category denies go under
        # `categories`). The first matching deny names the Report reason.
        coverage = dns_rules.CategoryCoverage.load(
            self._conn, devices, now, sizes=sizes, applicability=applicability,
        )
        return [
            *dns_rules.HeldDeviceRules(self._conn, self._block_page_ip).rules(),
            *dns_rules.DomainDenyRules(self._conn, devices, "bump", policy).rules(),
            *dns_rules.DomainDenyRules(self._conn, devices, "splice", policy).rules(),
            *dns_rules.NativeFreeRules(self._conn, devices, coverage, now).rules(),
            *dns_rules.EmbeddedPlayerRules(self._conn, devices, now, policy=policy).rules(),
            *dns_rules.SiteRules(self._conn, devices).rules(),
            *dns_rules.CategoryScopeBypassRules(
                self._conn, devices, now, sizes=sizes, applicability=applicability, policy=policy,
            ).rules(),
            *dns_rules.AntiDohRules().rules(),
            *dns_rules.EchStripRules(devices).rules(),
            *dns_rules.AlwaysAllowRules(self._conn, devices, policy).rules(),
        ]

    def _categories(
        self, devices: dns_rules.EligibleDevices, sizes: dict[int, int], applicability: dns_rules.CategoryApplicability,
        now: datetime,
    ) -> list[dict]:
        rules = dns_rules.CategoryRules(
            self._conn, devices, now, self._category_list, sizes, applicability,
        ).rules()
        return [rule.to_json() for rule in rules]

    def _category_list(self, category_id: int) -> dns_rules.CategoryList | None:
        if self._sets is not None:
            return self._sets.export(self._conn, category_id)
        return dns_sets.CategoryEntries.read(self._conn, category_id)

    def _filter_lists(self) -> list[dict]:
        lists = []
        for row in self._conn.execute(
            "SELECT id, name, url, rules_version FROM filter_lists WHERE enabled = 1 ORDER BY id"
        ):
            version = self._filter_list_version(row)
            if version is not None:
                # A list without an address is the household's own: its custom answers apply in either scope.
                lists.append({"id": row["id"], "name": row["name"], "version": version, "own": row["url"] is None})
        return lists

    def _filter_list_version(self, row: sqlite3.Row) -> int | None:
        # The files' own version, so the plugin never gets a policy naming files it can't load yet;
        # without the files, the database's (0: never compiled).
        if self._filter_list_files is not None:
            return self._filter_list_files.version(row["id"])
        return row["rules_version"] or None

    def _safesearch(self, devices: dns_rules.EligibleDevices) -> dict:
        # A person's 'on' or 'off' overrides the household switch on their devices; a device without a
        # person follows it. An address two people's devices share is on when either person has it on.
        choices = {
            row["id"]: row["safesearch"]
            for row in self._conn.execute("SELECT id, safesearch FROM users WHERE safesearch IS NOT NULL")
        }
        on = {device["ipv4_address"] for device in devices if choices.get(device["user_id"]) == "on"}
        off = {device["ipv4_address"] for device in devices if choices.get(device["user_id"]) == "off"} - on

        return {
            "default": db.get_setting(self._conn, "safesearch_enabled", "0") == "1",
            "on": sorted(on),
            "off": sorted(off),
            "rewrites": safesearch_table.shared().rewrites(self._conn),
        }

    def _local_names(self) -> list[dict]:
        """OptiGate's own hostname first, answered with the block-page address, when there is one; then
        the admin's names in name order. A row with the hostname's name, or one that isn't a valid local
        name, is left out: the plugin refuses a whole policy over one bad entry, and the first entry for a
        name wins anyway."""
        hostname = db.optigate_hostname(self._conn)
        entries = [] if self._block_page_ip is None else [{"name": hostname, "a": self._block_page_ip}]

        for row in self._conn.execute("SELECT name, answer FROM dns_local_names ORDER BY name"):
            if self._block_page_ip is not None and row["name"] == hostname:
                continue
            try:
                entries.append(LocalName(row["name"], row["answer"]).to_policy())
            except ValueError:
                continue
        return entries

    def _protections(self) -> dict:
        return dns_protections.ProtectionSettings.load(self._conn).to_json()


class PolicyFileWriter:
    """policy.json on the optigate_dns volume: replaced atomically, mode 0644, and only when the version
    changed, so `generated_at` keeps meaning "when this content first appeared". The file is parsed
    again only when its size or time changes."""

    def __init__(self, directory: str) -> None:
        if not directory:
            raise ValueError("PolicyFileWriter needs a directory")
        self._file = AtomicFile(os.path.join(directory, dns_layout.POLICY_FILE))
        self._read_at: tuple[int, int] | None = None
        self._read_version: str | None = None

    @property
    def path(self) -> str:
        return self._file.path

    def write(self, policy: dict) -> bool:
        if self._current_version() == policy["version"]:
            return False
        self._file.write_text(json.dumps(policy, sort_keys=True, separators=(",", ":")))
        return True

    def _current_version(self) -> str | None:
        try:
            stat = os.stat(self._file.path)
        except OSError:
            return None

        file_state = (stat.st_mtime_ns, stat.st_size)
        if file_state != self._read_at:
            self._read_version = self._version_in_file()
            self._read_at = file_state

        return self._read_version

    def _version_in_file(self) -> str | None:
        try:
            with open(self._file.path, encoding="utf-8") as f:
                current = json.load(f)
        except (OSError, ValueError):
            return None
        return current.get("version") if isinstance(current, dict) else None


class DnsPolicySync:
    """One cycle: compile the policy (exporting the category sets it names first, and naming only filter
    lists whose files are complete), write it when it
    changed, record its version in the dns_policy_version setting, which Health compares with the
    plugin's status.json, and delete the set files it no longer names."""

    def __init__(
        self, conn: sqlite3.Connection, writer: PolicyFileWriter, compiler: PolicyCompiler,
        sets: dns_sets.CategorySetExporter | None = None,
    ) -> None:
        self._conn = conn
        self._writer = writer
        self._compiler = compiler
        self._sets = sets

    @classmethod
    def for_directory(cls, conn: sqlite3.Connection, directory: str, block_page_ip: str | None) -> DnsPolicySync:
        """The policy, its category set files and the filter list files, all in `directory`."""
        sets = dns_sets.CategorySetExporter(directory)
        compiler = PolicyCompiler(conn, block_page_ip, sets=sets, filter_lists=FilterListFiles(directory))
        return cls(conn, PolicyFileWriter(directory), compiler, sets)

    def run_once(self, now: datetime | None = None) -> bool:
        policy = self._compiler.compile(now or datetime.now(timezone.utc))

        written = self._writer.write(policy)
        if written:
            log.info(
                "dns policy %s written: %d rules, %d devices",
                policy["version"][:dns_layout.POLICY_VERSION_SHOWN], len(policy["rules"]), len(policy["devices"]),
            )

        # After the file, so the setting never names a version the file doesn't have yet.
        if db.get_setting(self._conn, dns_layout.POLICY_VERSION_SETTING) != policy["version"]:
            db.set_setting(self._conn, dns_layout.POLICY_VERSION_SETTING, policy["version"])

        # After the policy, so the plugin never loads a policy whose set file is already gone.
        if self._sets is not None:
            self._sets.remove_unreferenced({category["id"] for category in policy["categories"]})
        return written


def run_loop(
    interval: float,
    directory: str,
    block_page_ip: str | None,
    on_error: Callable[[Exception], None] | None = None,
    on_success: Callable[[], None] | None = None,
) -> PeriodicTask:
    """DnsPolicySync every `interval` seconds on its own thread, with a connection opened on that
    thread (sqlite3 connections are thread-affine), the same shape as the other controller loops."""
    return PeriodicTask.with_built(
        interval,
        lambda conn: DnsPolicySync.for_directory(conn, directory, block_page_ip),
        lambda sync: sync.run_once(),
        thread_name="dns-policy-sync", on_error=on_error, on_success=on_success,
    )
