#!/usr/bin/env python3
"""The blocked-services catalog (docs/features/blocked-services.md): popular apps and sites, each a list of
adblock-style rules, that an admin blocks with one switch as a category (common/service_categories.py).

The controller downloads the list with the filter lists (controller/service_catalog_sync.py), checks it
(ServiceCatalog.parse) and keeps the last good copy in the service_catalog table (ServiceCatalogStore). The
dashboard shows it and the policy compiler reads each service's category answer from it. A rule becomes a
category entry through ServiceRule; a rule that can't be one is listed with its reason, never guessed at.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from functools import cached_property
from typing import Callable

import category_fetch
import db
from category_fetch import CategoryFetchError
from filterlist_parser import FilterListParser, Rewrite

log = logging.getLogger("service_catalog")

# HostlistsRegistry's list (GPL-3.0), fetched on each box at run time and never bundled.
SOURCE_URL = "https://adguardteam.github.io/HostlistsRegistry/assets/services.json"

UPDATED_AT_SETTING = "service_catalog_updated_at"
ERROR_SETTING = "service_catalog_error"

# The download's bounds: a list past any of them is refused whole and the stored one stays. The list of
# 2026-10-08 had 142 services, at most 443 rules in one, and was about 300 KB.
MAX_CATALOG_CHARS = 8 * 1024 * 1024
MAX_SERVICES = 1000
MAX_RULES_PER_SERVICE = 2000
MAX_RULE_LENGTH = 1024
NAME_MAX_LENGTH = 100
ERROR_MAX_LENGTH = 500
ID_PATTERN = re.compile(r"[a-z0-9_]{1,64}")

# Why a service's rule isn't one of its category's entries.
SKIP_REASONS = (
    "exception", "regex", "address", "dnstype", "denyallow", "custom_answer", "client", "modifier", "unsupported",
)

# How a category's hits are answered: the block (with the block page when the category asks for it), or the
# refusal every entry of a service asks for.
BLOCK = "block"
NXDOMAIN = "nxdomain"
NODATA = "nodata"
CATEGORY_ANSWERS = (BLOCK, NXDOMAIN, NODATA)


class CatalogError(ValueError):
    """A downloaded catalog that fails the checks; the stored one stays."""


@dataclass(frozen=True)
class ServiceRule:
    """One of a service's rules read as a category entry: `pattern` is what category_domains stores (a regex
    body matched as the name and its subdomains), or None with the skip `reason`. `answer` is the refusal the
    rule asks for (BLOCK unless it rewrites the name to NXDOMAIN or an empty answer)."""

    text: str
    pattern: str | None
    reason: str | None
    answer: str = BLOCK

    # $dnsrewrite answers (filterlist_parser.Rewrite's canonical form) that only refuse the name, and the
    # answer each asks for. REFUSED makes a device try another server and SERVFAIL reads as a failure, so
    # those block; 0.0.0.0 and :: are how blocking lists block.
    _REFUSALS = {
        "NXDOMAIN;;": NXDOMAIN,
        "NOERROR;;": NODATA,
        "REFUSED;;": BLOCK,
        "SERVFAIL;;": BLOCK,
        "NOERROR;A;0.0.0.0": BLOCK,
        "NOERROR;AAAA;::": BLOCK,
    }
    # Options that change which rule a $... rule is, by the skip reason they give.
    _OPTION_REASONS = {"dnstype": "dnstype", "denyallow": "denyallow", "client": "client", "ctag": "client"}
    _EXCEPTION = "@@"
    _REGEX = "/"
    _ANCHOR = "||"
    # The parser writes a wildcard name as this wrapper around the body a category entry stores.
    _WILDCARD_START = r"(?i)(?:^|\.)(?:"
    _WILDCARD_END = r")$"

    @classmethod
    def of(cls, text: str) -> ServiceRule:
        text = text.strip()
        if text.startswith(cls._EXCEPTION):
            return cls(text, None, "exception")
        if text.startswith(cls._REGEX):
            return cls(text, None, "regex")

        body, _, options = text.partition("$")
        answer, reason = cls._options(options)
        if reason is not None:
            return cls(text, None, reason)
        pattern, reason = cls._pattern(body)
        return cls(text, pattern, reason, answer)

    @classmethod
    def _options(cls, options: str) -> tuple[str, str | None]:
        """(the answer the options ask for, the skip reason or None). Read here, never by the parser: a
        category entry has no options, so any that changes the rule's meaning keeps it out."""
        answer = BLOCK
        for option in filter(None, (part.strip() for part in options.split(","))):
            name, has_value, value = option.partition("=")
            name = name.lstrip("~").strip().lower()
            if name == "important" and not has_value:
                continue
            if name == "empty" and not has_value:
                answer = NODATA
            elif name == "dnsrewrite":
                refusal = cls._REFUSALS.get(Rewrite.canonical(value, allow=False) or "")
                if refusal is None:
                    return BLOCK, "custom_answer"
                answer = refusal
            else:
                return BLOCK, cls._OPTION_REASONS.get(name, "modifier")
        return answer, None

    @classmethod
    def _pattern(cls, body: str) -> tuple[str | None, str | None]:
        """A category entry always covers the subdomains, so `|`, `||` and no anchor all read as `||`."""
        anchored = cls._ANCHOR + body.lstrip("|")
        rules = FilterListParser().parse(anchored).rules
        if len(rules) != 1:
            return None, "unsupported"
        rule = rules[0]
        if rule.match == "suffix":
            # As category_fetch stores a subscription's names, so the policy's set file holds it.
            return re.escape(rule.value), None
        if rule.match == "ip":
            return None, "address"
        if rule.match == "regex" and rule.value.startswith(cls._WILDCARD_START) and rule.value.endswith(
            cls._WILDCARD_END
        ):
            return rule.value[len(cls._WILDCARD_START):-len(cls._WILDCARD_END)], None
        return None, "unsupported"


@dataclass(frozen=True)
class CatalogService:
    """One service as listed: its id, name, group and rules."""

    id: str
    name: str
    group: str
    rules: tuple[str, ...]

    @cached_property
    def mapped(self) -> tuple[ServiceRule, ...]:
        """Each rule read as an entry, in the list's order."""
        return tuple(ServiceRule.of(rule) for rule in self.rules)

    def entries(self) -> list[str]:
        """The category entries, each once, in first-seen order."""
        return list(dict.fromkeys(rule.pattern for rule in self.mapped if rule.pattern is not None))

    def answer(self) -> str:
        """The refusal every rule that is an entry asks for, when they all ask for the same one; else BLOCK
        (a mix, or no entries at all)."""
        answers = {rule.answer for rule in self.mapped if rule.pattern is not None}
        return answers.pop() if len(answers) == 1 else BLOCK

    def skipped(self) -> list[ServiceRule]:
        """The rules that aren't entries, each with its reason."""
        return [rule for rule in self.mapped if rule.pattern is None]


class ServiceCatalog:
    """The services of one catalog, in id order."""

    def __init__(self, services: list[CatalogService]) -> None:
        ids = [service.id for service in services]
        if len(set(ids)) != len(ids):
            raise CatalogError("a service id is listed twice")
        self.services = sorted(services, key=lambda service: service.id)

    @classmethod
    def parse(cls, text: str) -> ServiceCatalog:
        """The downloaded catalog, checked whole: one bad service refuses all of it, since a half-applied
        catalog would silently freeze or drop services. Other keys (icons, the groups' names) are ignored."""
        if len(text) > MAX_CATALOG_CHARS:
            raise CatalogError(f"the catalog is over {MAX_CATALOG_CHARS} characters")
        try:
            data = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise CatalogError(f"the catalog isn't JSON: {exc}") from exc
        listed = data.get("blocked_services") if isinstance(data, dict) else None
        if not isinstance(listed, list) or not 1 <= len(listed) <= MAX_SERVICES:
            raise CatalogError(f"the catalog needs a list of 1 to {MAX_SERVICES} blocked_services")
        return cls([cls._service(index, item) for index, item in enumerate(listed)])

    @staticmethod
    def _service(index: int, item: object) -> CatalogService:
        if not isinstance(item, dict):
            raise CatalogError(f"service {index} isn't an object")
        service_id, group, name, rules = item.get("id"), item.get("group"), item.get("name"), item.get("rules")
        if not isinstance(service_id, str) or not ID_PATTERN.fullmatch(service_id):
            raise CatalogError(f"service {index} has no valid id")
        if not isinstance(group, str) or not ID_PATTERN.fullmatch(group):
            raise CatalogError(f"service {service_id!r} has no valid group")
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= NAME_MAX_LENGTH or not name.isprintable():
            raise CatalogError(f"service {service_id!r} has no valid name")
        if not isinstance(rules, list) or len(rules) > MAX_RULES_PER_SERVICE:
            raise CatalogError(f"service {service_id!r} needs a list of at most {MAX_RULES_PER_SERVICE} rules")
        if not all(isinstance(rule, str) and 1 <= len(rule) <= MAX_RULE_LENGTH for rule in rules):
            raise CatalogError(f"service {service_id!r} has a rule that isn't 1 to {MAX_RULE_LENGTH} characters")
        return CatalogService(service_id, name, group, tuple(rules))


class ServiceCatalogStore:
    """The stored catalog (the service_catalog table) and its download status."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def replace(self, catalog: ServiceCatalog, now: str) -> None:
        """The whole catalog in one transaction, so a reader never sees half of it."""
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM service_catalog")
            self._conn.executemany(
                "INSERT INTO service_catalog (id, name, group_id, rules_json) VALUES (?, ?, ?, ?)",
                [(service.id, service.name, service.group, json.dumps(list(service.rules)))
                 for service in catalog.services],
            )
            db.set_setting(self._conn, UPDATED_AT_SETTING, now)
            self._conn.execute("DELETE FROM settings WHERE key = ?", (ERROR_SETTING,))

    def record_error(self, text: str) -> None:
        db.set_setting(self._conn, ERROR_SETTING, text[:ERROR_MAX_LENGTH])

    def services(self) -> list[CatalogService]:
        return [self._service(row) for row in self._conn.execute("SELECT * FROM service_catalog ORDER BY id")]

    def service(self, service_id: str) -> CatalogService | None:
        row = self._conn.execute("SELECT * FROM service_catalog WHERE id = ?", (service_id,)).fetchone()
        return None if row is None else self._service(row)

    def updated_at(self) -> str | None:
        return db.get_setting(self._conn, UPDATED_AT_SETTING)

    def error(self) -> str | None:
        return db.get_setting(self._conn, ERROR_SETTING)

    @staticmethod
    def _service(row: sqlite3.Row) -> CatalogService:
        return CatalogService(row["id"], row["name"], row["group_id"], tuple(json.loads(row["rules_json"])))


class ServiceCatalogDownload:
    """One download of the catalog: fetched, checked, stored; a failure keeps the stored catalog. The fetch is
    category_fetch's (public-only redirects, its timeout and size cap), looked up at each download so a test's
    patch of category_fetch._fetch reaches it."""

    def __init__(self, conn: sqlite3.Connection, fetch: Callable[[str], str] | None = None) -> None:
        self._store = ServiceCatalogStore(conn)
        self._fetch = fetch

    def run_once(self) -> bool:
        """Whether a new catalog was stored. The same failure is logged once, not on every cycle."""
        try:
            catalog = ServiceCatalog.parse((self._fetch or category_fetch._fetch)(SOURCE_URL))
        except (CategoryFetchError, CatalogError) as exc:
            error = str(exc)[:ERROR_MAX_LENGTH]
            if error != self._store.error():
                log.warning("service catalog not updated: %s", error)
            self._store.record_error(error)
            return False
        self._store.replace(catalog, db.now_iso())
        log.info("service catalog updated: %d services", len(catalog.services))
        return True
