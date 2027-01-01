"""Rules -> Filters -> Filter lists (docs/features/filter-lists.md): the household's ad and tracker
lists. The controller fetches and compiles them (controller/filter_lists_sync.py) and the OptiGate DNS App
applies them; every change to a list asks the controller to update the lists within a minute. Whose custom
answers apply ("Custom answers from") rides in the next policy, with no list compiled again.
Rules -> Filters -> Custom rules edits the text of the lists without an address (the household's
Custom rules list first) and checks it line by line the way the controller reads it (LocalRules)."""
from __future__ import annotations

import sqlite3
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass

import db
from client_refs import ClientDirectory
from filter_lists import REWRITE_SCOPE_SETTING, REWRITE_SCOPES, RUN_NOW_SETTING, RewriteScope, SkipCounts
from filterlist_parser import ClientNames, Diagnostic, FilterListParser
from filterlist_preprocess import IncludeError, ListPreprocessor
from services.dns_apply import apply_note
from services.categories import validate_subscription_url
from services.result import Notice, ServiceError, chain, not_found

_CONFLICT = 409

# The Custom rules editor's bounds: the text of one list without an address (UTF-8 KiB, lines), and how
# many skipped or left-out lines one check lists.
RULES_MAX_KIB = 2048
RULES_MAX_LINES = 50_000
CHECK_SHOWN_MAX = 1000
_BYTES_PER_KIB = 1024
# How many texts' checks are kept: more than a household has lists without an address.
KEPT_CHECKS = 8


def _listed_order(row: sqlite3.Row) -> tuple:
    """Built-in lists first, then by name whatever its capitals (casefold and NFKD keep an accented capital
    with its letter, unlike NOCASE), then id."""
    return not row["builtin"], unicodedata.normalize("NFKD", row["name"].casefold()), row["id"]


class FilterLists:
    """The filter_lists rows the admin sees and changes."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def view(self) -> dict:
        rows = sorted(self._conn.execute("SELECT * FROM filter_lists").fetchall(), key=_listed_order)
        return {
            "items": [
                {
                    "id": row["id"], "name": row["name"], "url": row["url"], "local": row["url"] is None,
                    "enabled": bool(row["enabled"]), "allowlist": bool(row["allowlist"]),
                    "builtin": bool(row["builtin"]),
                    "rule_count": row["rule_count"], "skipped_count": row["skipped_count"],
                    "skipped_by": SkipCounts.read(row["skipped_by"]).as_dict(),
                    "excluded_count": row["excluded_count"],
                    "last_synced_at": row["last_synced_at"], "last_error": row["last_error"],
                }
                for row in rows
            ],
            "update_requested_at": db.get_setting(self._conn, RUN_NOW_SETTING),
            "rewrite_scope": RewriteScope.load(self._conn),
        }

    def add(self, name: str, url: str, allowlist: bool) -> Notice:
        name = (name or "").strip()
        if not name:
            raise ServiceError("filter_lists.add.no_name", "Give the list a name.", field="name")
        try:
            # The category subscription check: no private, loopback, link-local, reserved or multicast
            # address and no localhost; the fetch re-checks every redirect (internal #102).
            url = validate_subscription_url((url or "").strip())
        except ServiceError as exc:
            raise ServiceError(exc.code, exc.text, params=exc.params, status=exc.status, field="url") from exc

        with db.transaction(self._conn):
            if self._conn.execute("SELECT 1 FROM filter_lists WHERE url = ? OR name = ?", (url, name)).fetchone():
                raise ServiceError(
                    "filter_lists.add.duplicate", "A list with that name or address already exists.",
                    status=_CONFLICT,
                )
            self._conn.execute(
                "INSERT INTO filter_lists (name, url, allowlist, created_at) VALUES (?, ?, ?, ?)",
                (name, url, int(allowlist), db.now_iso()),
            )
            self._request_update()
        return chain(Notice("filter_lists.add.done", f"Added {name}.", {"name": name}), [apply_note(self._conn)])

    def set_enabled(self, list_id: int, enabled: bool) -> Notice:
        with db.transaction(self._conn):
            row = self._conn.execute("SELECT name FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
            if row is None:
                raise not_found("filter_lists.not_found", "That list no longer exists.")
            self._conn.execute("UPDATE filter_lists SET enabled = ? WHERE id = ?", (int(enabled), list_id))
            self._request_update()

        if enabled:
            notice = Notice("filter_lists.enabled", f"Turned on {row['name']}.", {"name": row["name"]})
        else:
            notice = Notice("filter_lists.disabled", f"Turned off {row['name']}.", {"name": row["name"]})
        return chain(notice, [apply_note(self._conn)])

    def delete(self, list_id: int) -> Notice:
        with db.transaction(self._conn):
            row = self._conn.execute("SELECT name, builtin FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
            if row is None:
                raise not_found("filter_lists.not_found", "That list no longer exists.")
            if row["builtin"]:
                raise ServiceError("filter_lists.delete.builtin", "Built-in lists can be turned off, not removed.")
            self._conn.execute("DELETE FROM filter_lists WHERE id = ?", (list_id,))
            self._request_update()
        notice = Notice("filter_lists.delete.done", f"Removed {row['name']}.", {"name": row["name"]})
        return chain(notice, [apply_note(self._conn)])

    def update_now(self) -> Notice:
        self._request_update()
        return chain(Notice("filter_lists.update.requested", "Updating every list."), [apply_note(self._conn)])

    def set_rewrite_scope(self, scope: str) -> Notice:
        """Whose custom answers apply: "own" (lists without an address) or "all"."""
        if scope not in REWRITE_SCOPES:
            raise ServiceError("filter_lists.rewrite_scope.invalid", "Choose your own lists or every list.", field="scope")
        db.set_setting(self._conn, REWRITE_SCOPE_SETTING, scope)
        notice = Notice("filter_lists.rewrite_scope.saved", "Saved. The DNS server applies it within a few seconds.")
        return chain(notice, [apply_note(self._conn)])

    def _request_update(self) -> None:
        db.set_setting(self._conn, RUN_NOW_SETTING, db.now_iso())


@dataclass(frozen=True)
class RulesCheck:
    """What the controller makes of a list's text: its lines, its rules, its skipped lines by reason, the
    lines a !#if left out, and each skipped or left-out line (filterlist_parser.Diagnostic) in line order."""

    lines: int
    rules: int
    skipped_by: Mapping[str, int]
    excluded: int
    diagnostics: tuple[Diagnostic, ...]

    @property
    def skipped(self) -> int:
        return sum(self.skipped_by.values())

    def to_json(self) -> dict:
        """The API's form: the first CHECK_SHOWN_MAX skipped or left-out lines, and how many there are."""
        return {
            "lines": self.lines, "rules": self.rules, "skipped": self.skipped,
            "skipped_by": SkipCounts(self.skipped_by).as_dict(), "excluded": self.excluded,
            "diagnostics": [line._asdict() for line in self.diagnostics[:CHECK_SHOWN_MAX]],
            "diagnostics_total": len(self.diagnostics),
        }


class LocalRules:
    """Reads the text of a list without an address the way controller/filter_lists_sync.py compiles it: its
    !#if blocks applied (common/filterlist_preprocess.py; nothing is fetched, so an !#include line is a
    skip), then parsed with its $client names looked up in `clients` (common/client_refs.py)."""

    def __init__(self, clients: ClientNames) -> None:
        self._clients = clients
        self._preprocessor = ListPreprocessor(self._fetch)

    def check(self, text: str, allowlist: bool = False) -> RulesCheck:
        expanded = self._preprocessor.expand(text, None)
        parsed = FilterListParser(
            allowlist=allowlist, excluded=expanded.excluded, diagnostics=True, clients=self._clients, fetched=False,
        ).parse(expanded.text)
        return RulesCheck(
            len(expanded.text.splitlines()), len(parsed.rules), dict(parsed.skipped_by), parsed.excluded,
            tuple(parsed.diagnostics),
        )

    @staticmethod
    def _fetch(url: str) -> str:
        """Never reached: a list without an address has nothing to resolve an include against."""
        raise IncludeError(f"a list without an address can't include {url}")


class KeptChecks:
    """The checks of the texts read last, so the folded card's count costs a long list's check (about a
    second at the bounds) once, not on every load. A check holds while the $client names it knew do."""

    def __init__(self, kept: int = KEPT_CHECKS) -> None:
        self._kept = kept
        self._checks: OrderedDict[tuple, RulesCheck] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, clients: ClientDirectory, text: str, allowlist: bool) -> RulesCheck:
        key = (text, allowlist, clients.names())
        with self._lock:
            check = self._checks.get(key)
        if check is None:
            check = LocalRules(clients).check(text, allowlist)
        with self._lock:
            self._checks[key] = check
            self._checks.move_to_end(key)
            while len(self._checks) > self._kept:
                self._checks.popitem(last=False)
        return check


_KEPT_CHECKS = KeptChecks()


class RulesText:
    """The Custom rules editor's bounds on one list's text."""

    @staticmethod
    def bounded(text: str) -> str:
        """`text`, unless it is over the bounds or holds what SQLite can't store as text (a lone surrogate)."""
        try:
            size = len(text.encode("utf-8"))
        except UnicodeEncodeError:
            raise ServiceError(
                "filter_lists.rules.not_text", "These rules hold characters that aren't text.", field="rules_text",
            ) from None
        if size > RULES_MAX_KIB * _BYTES_PER_KIB:
            raise ServiceError(
                "filter_lists.rules.too_big", f"These rules are too long: at most {RULES_MAX_KIB} KiB.",
                params={"max_kib": RULES_MAX_KIB}, field="rules_text",
            )
        if len(text.splitlines()) > RULES_MAX_LINES:
            raise ServiceError(
                "filter_lists.rules.too_many_lines", f"These rules have too many lines: at most {RULES_MAX_LINES}.",
                params={"max_lines": RULES_MAX_LINES}, field="rules_text",
            )
        return text


class LocalRulesEditor:
    """Rules -> Filters -> Custom rules: the lists without an address, their checks and their saves."""

    def __init__(self, conn: sqlite3.Connection, checks: KeptChecks = _KEPT_CHECKS) -> None:
        self._conn = conn
        self._checks = checks

    def view(self) -> dict:
        """Every list without an address, the household's Custom rules first, with its text and how many rules
        that holds (the lists' rule_count waits for the controller, and only for a list that is on); and the
        bounds."""
        rows = sorted(self._conn.execute("SELECT * FROM filter_lists WHERE url IS NULL").fetchall(),
                      key=_listed_order)
        clients = ClientDirectory.load(self._conn)
        return {
            "items": [
                {
                    "id": row["id"], "name": row["name"], "builtin": bool(row["builtin"]),
                    "enabled": bool(row["enabled"]), "allowlist": bool(row["allowlist"]),
                    "rules_text": row["rules_text"] or "",
                    "rules": self._checks.check(clients, row["rules_text"] or "", bool(row["allowlist"])).rules,
                }
                for row in rows
            ],
            "max_kib": RULES_MAX_KIB,
            "max_lines": RULES_MAX_LINES,
        }

    def check(self, text: str, list_id: int | None = None) -> dict:
        """What the controller would make of `text` as the rules of a list without an address (the list
        `list_id` names, read as an allowlist when it is one)."""
        text = RulesText.bounded(text)
        allowlist = False if list_id is None else bool(self._local_row(list_id)["allowlist"])
        return self._checked(text, allowlist)

    def save(self, list_id: int, text: str) -> tuple[Notice, dict]:
        """Stores the rules of a list without an address and asks the controller to compile them within a
        minute; returns the notice and the stored text's check."""
        text = RulesText.bounded(text)
        with db.transaction(self._conn):
            row = self._local_row(list_id)
            self._conn.execute("UPDATE filter_lists SET rules_text = ? WHERE id = ?", (text, list_id))
            db.set_setting(self._conn, RUN_NOW_SETTING, db.now_iso())
        saved = Notice("filter_lists.rules.saved", f"Saved {row['name']}.", {"name": row["name"]})
        # The row read in the transaction: the list may be removed by now, and the save still stands.
        return chain(saved, [apply_note(self._conn)]), self._checked(text, bool(row["allowlist"]))

    def _checked(self, text: str, allowlist: bool) -> dict:
        return self._checks.check(ClientDirectory.load(self._conn), text, allowlist).to_json()

    def _local_row(self, list_id: int) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT name, url, allowlist FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
        if row is None:
            raise not_found("filter_lists.not_found", "That list no longer exists.")
        if row["url"] is not None:
            raise ServiceError(
                "filter_lists.rules.not_local", "Only a list without an address can be edited here.",
                status=_CONFLICT,
            )
        return row
