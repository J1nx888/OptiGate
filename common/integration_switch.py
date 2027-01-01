#!/usr/bin/env python3
"""Switching an integration on and off (internal #172,
the internal design notes).

Off means nothing at all: while an integration is off, none of its rows
are in `domains`, `domain_paths` or the `*_domains` tables, so the
proxy, sni-router's list and the DNS rules are what they would be on an
install that never had it. Nothing else has to check the switch.

The rows are not deleted, they are stashed: one JSON document per
integration in `integration_stash`, holding each domain row with its
path rules and who it was assigned to. Switching on puts them back
exactly as they were (an edited path rule, a changed note), then adds
any default the stash doesn't have. With no stash, switching on creates
the defaults.

A site the parent already had a rule for is lent, not replaced: the rule
is set aside in the row and given back when the integration is switched
off (common/site_row.py, internal #823). A default row that only names a site
the player needs leaves the parent's rule for it alone.

Rows are never both live and stashed, and reconcile() makes the tables
match the switch whatever state it finds.

Every function here writes; call them inside the caller's transaction
(db.transaction()). An integration watched through an embedded player
(integration_registry.Embed, YouTube) has one domain row, its player's
host, which follows the switch and its people through
sync_embed_domain() instead of the stash. set_enabled() and set_person()
switch such an integration too when its people are rows of
integration_people (every one but YouTube, whose page sets
users.youtube_stage): switches_people().

Stdlib only: copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import json
import sqlite3

import crunchyroll_defaults
import db
import integration_registry
from site_row import SiteRow

STASH_VERSION = 1

_DOMAIN_COLUMNS = ("pattern", "mode", "kind", "is_global", "protected", "note", "created_at")
# (assignment table, column, target table, the target's lasting name).
# Stashed by that name, not by id: ids change when a backup is restored.
_ASSIGNMENTS = (
    ("user_domains", "user_id", "users", "username"),
    ("group_domains", "group_id", "groups", "name"),
    ("device_domains", "device_id", "devices", "mac_address"),
)


def _crunchyroll_defaults() -> list[dict]:
    rows = [
        {"pattern": pattern, "mode": "splice", "kind": "generic", "note": note}
        for pattern, note in crunchyroll_defaults.GLOBAL_SPLICE_DOMAINS
    ] + [
        {"pattern": pattern, "mode": "trusted", "kind": "generic", "note": note}
        for pattern, note in crunchyroll_defaults.TRUSTED_DOMAINS
    ]
    rows.append({
        "pattern": crunchyroll_defaults.DOMAIN_PATTERN, "mode": "bump", "kind": "crunchyroll",
        "note": crunchyroll_defaults.DOMAIN_NOTE,
    })
    return rows


# What each integration owns in the domain table. An integration that
# needs SSL-Bump declares its domain rows here, and nowhere else.
_DEFAULT_DOMAINS = {integration_registry.CRUNCHYROLL: _crunchyroll_defaults}
# (pattern of the domain the path rules belong to, the rules, the setting
# that records which rules this install has been given).
_DEFAULT_PATHS = {
    integration_registry.CRUNCHYROLL: (
        crunchyroll_defaults.DOMAIN_PATTERN,
        crunchyroll_defaults.CRUNCHYROLL_PATHS,
        crunchyroll_defaults.SEEDED_PATHS_SETTING,
    ),
}
# Default path rules an earlier release gave and this one takes back.
_RETIRED_PATHS = {integration_registry.CRUNCHYROLL: crunchyroll_defaults.RETIRED_PATHS}
# Who an integration restricted before it had a per-person switch.
# Crunchyroll: everyone (a person with no approved show could watch nothing).
_PEOPLE_BEFORE_SWITCHES_SQL = {integration_registry.CRUNCHYROLL: "SELECT id AS user_id FROM users"}


def manages_rows(key: str) -> bool:
    """Whether this module switches `key`. An unknown key raises."""
    integration_registry.get(key)
    return key in _DEFAULT_DOMAINS


def _require(key: str) -> None:
    if not manages_rows(key):
        raise ValueError(f"integration_switch does not manage {key!r}")


def switches_people(key: str) -> bool:
    """Whether set_enabled() / set_person() switch `key` by its
    decrypted host's domain row: an integration with an embedded player
    or a site of its own, whose people are rows of integration_people. An
    unknown key raises."""
    entry = integration_registry.get(key)
    return entry.decrypted is not None and key != integration_registry.YOUTUBE


def _require_switchable(key: str) -> None:
    if not (manages_rows(key) or switches_people(key)):
        raise ValueError(f"integration_switch does not switch {key!r}")


def owned_patterns(key: str) -> list[str]:
    """The patterns of the integration's default domain rows."""
    _require(key)
    return [row["pattern"] for row in _DEFAULT_DOMAINS[key]()]


def owned_domain_ids(conn: sqlite3.Connection, key: str) -> list[int]:
    """The live `domains` rows that belong to the integration: its
    protected default rows. A row an admin added themselves with the same
    pattern (possible only while the integration was off) is theirs."""
    patterns = owned_patterns(key)
    marks = ", ".join("?" for _ in patterns)
    return [
        row["id"] for row in conn.execute(
            f"SELECT id FROM domains WHERE protected = 1 AND pattern IN ({marks}) ORDER BY pattern", patterns,
        )
    ]


def has_stash(conn: sqlite3.Connection, key: str) -> bool:
    return conn.execute("SELECT 1 FROM integration_stash WHERE integration = ?", (key,)).fetchone() is not None


_STASH_MODES = ("splice", "bump", "trusted")
_STASH_KINDS = ("generic", "crunchyroll")


def check_stash(document) -> None:
    """Raises ValueError unless `document` (a stash's parsed JSON) is one
    _restore() can put back. For a stash that comes from outside: a
    backup file (common/backup.py)."""
    if not isinstance(document, dict) or document.get("version") != STASH_VERSION:
        raise ValueError(f"not a version {STASH_VERSION} stash")
    domains = document.get("domains")
    if not isinstance(domains, list):
        raise ValueError("no list of domains")
    for entry in domains:
        if not isinstance(entry, dict):
            raise ValueError("a domain that isn't an object")
        missing = [column for column in _DOMAIN_COLUMNS if column not in entry]
        if missing:
            raise ValueError(f"a domain with no {missing[0]}")
        if not isinstance(entry["pattern"], str) or not entry["pattern"]:
            raise ValueError("a domain with no pattern")
        if entry["mode"] not in _STASH_MODES or entry["kind"] not in _STASH_KINDS:
            raise ValueError(f"an unknown mode or kind for {entry['pattern']}")
        if not isinstance(entry["created_at"], str) or not isinstance(entry["note"], (str, type(None))):
            raise ValueError(f"a malformed row for {entry['pattern']}")
        if any(type(entry[column]) is not int for column in ("is_global", "protected")):
            raise ValueError(f"a malformed row for {entry['pattern']}")
        for name in ("paths",) + tuple(target for _table, _column, target, _name in _ASSIGNMENTS):
            values = entry.get(name, [])
            if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                raise ValueError(f"a malformed list of {name} for {entry['pattern']}")
        if "paths" not in entry:
            raise ValueError(f"no path rules listed for {entry['pattern']}")


def set_enabled(conn: sqlite3.Connection, key: str, enabled: bool) -> None:
    """The household switch. Approvals and who is switched on are kept
    either way."""
    _require_switchable(key)
    db.set_setting(conn, integration_registry.get(key).enabled_setting, "1" if enabled else "0")
    if manages_rows(key):
        reconcile(conn, key)
    else:
        sync_embed_domain(conn, key)


def set_person(conn: sqlite3.Connection, key: str, user_id: int, enabled: bool) -> None:
    """One person's switch: whether the integration manages them. For a
    row-managed integration it does not change what is decrypted; for an
    embedded player or a site of its own, that host is decrypted while
    anyone is on."""
    _require_switchable(key)
    if enabled:
        conn.execute("INSERT OR IGNORE INTO integration_people (integration, user_id) VALUES (?, ?)", (key, user_id))
    else:
        conn.execute("DELETE FROM integration_people WHERE integration = ? AND user_id = ?", (key, user_id))
    if switches_people(key):
        sync_embed_domain(conn, key)


def reconcile(conn: sqlite3.Connection, key: str) -> None:
    """Make the tables match the switch. On: the stash (if any) is put
    back and every default exists. Off: the integration's live rows (if
    any) are stashed. Safe to call at any time, in any state."""
    _require(key)
    if integration_registry.enabled(conn, key):
        _restore(conn, key)
        _ensure_defaults(conn, key)
    else:
        _stash(conn, key)


def managed_keys() -> tuple[str, ...]:
    return tuple(_DEFAULT_DOMAINS)


def reconcile_all(conn: sqlite3.Connection) -> None:
    for key in managed_keys():
        reconcile(conn, key)


def adopt_restored_rows(conn: sqlite3.Connection, key: str, kept_user_ids: list[int]) -> None:
    """After a backup that doesn't carry the switches (formats 1-7; from
    format 8 they are restored as they were, common/backup.py) replaced
    the configuration: the switch follows the backup. Such a
    backup holds the integration's rows exactly when it was on where the
    backup was made, so on a clean install the restore brings back a
    working integration. The people switched on are those who were on
    here before the restore and still exist (`kept_user_ids`). When there
    are none (a clean install) and it ends up on, everyone is switched on:
    the backup can't say who was, and leaving a person off would stop
    restricting them."""
    _require(key)
    enabled = bool(owned_domain_ids(conn, key))
    db.set_setting(conn, integration_registry.get(key).enabled_setting, "1" if enabled else "0")
    # Who was switched on is kept whether it ends up on or off.
    people = list(kept_user_ids)
    if enabled and not people:
        people = [row["user_id"] for row in conn.execute(_PEOPLE_BEFORE_SWITCHES_SQL[key])]
    for user_id in people:
        set_person(conn, key, user_id, True)
    reconcile(conn, key)


# ---- the decrypted host's domain row (an embedded player's or a site's) ----

def _decrypted(key: str) -> integration_registry.Embed | integration_registry.Site:
    decrypted = integration_registry.get(key).decrypted
    if decrypted is None:
        raise ValueError(f"{key!r} has no embedded player or site")
    return decrypted


def ensure_embed_domain(conn: sqlite3.Connection, key: str) -> int:
    """Create (or repair) the decrypted host's domains row (the player's
    or the site's): mode 'bump', for everyone, protected. Called through
    sync_embed_domain(). Returns its id. kind stays 'generic':
    authz_helper routes by host name
    (integration_registry.by_decrypted_host())."""
    embed = _decrypted(key)
    return SiteRow(conn, embed.domain_pattern).take("bump", embed.domain_note)


def sync_embed_domain(conn: sqlite3.Connection, key: str) -> bool:
    """Make the decrypted host's domains row (the player's or the site's)
    match the integration's state:
    it exists exactly while the household switch is on and at least one
    person is switched on, and is given back otherwise -- so with the
    integration off (or unused) the domain list, sni-router's list and
    what gets decrypted are what they would be without it. Returns
    whether the row exists afterwards. Call inside the caller's
    transaction, after changing the switch or a person."""
    embed = _decrypted(key)
    if integration_registry.people_switched_on(conn, key):
        ensure_embed_domain(conn, key)
        return True
    SiteRow(conn, embed.domain_pattern).give_back()
    return False


# ---- stash and restore ----

def _stash(conn: sqlite3.Connection, key: str) -> None:
    ids = owned_domain_ids(conn, key)
    if not ids:
        return  # already stashed, or never switched on: keep what is there
    domains = []
    for domain_id in ids:
        row = conn.execute("SELECT * FROM domains WHERE id = ?", (domain_id,)).fetchone()
        entry = {column: row[column] for column in _DOMAIN_COLUMNS}
        entry["paths"] = [
            r["pattern"] for r in conn.execute(
                "SELECT pattern FROM domain_paths WHERE domain_id = ? ORDER BY id", (domain_id,))
        ]
        for table, column, target, name in _ASSIGNMENTS:
            if row["own_rule"] is not None:
                break  # they are the parent's, and stay with the parent's rule
            entry[target] = [
                r["name"] for r in conn.execute(
                    f"SELECT t.{name} AS name FROM {table} a JOIN {target} t ON t.id = a.{column} "
                    f"WHERE a.domain_id = ? ORDER BY t.{name}", (domain_id,))
            ]
        domains.append(entry)
    # Live rows win over an older stash: they are the current configuration
    # (a backup restored while the integration is off lands here).
    conn.execute(
        "INSERT INTO integration_stash (integration, data, stashed_at) VALUES (?, ?, ?) "
        "ON CONFLICT(integration) DO UPDATE SET data = excluded.data, stashed_at = excluded.stashed_at",
        (key, json.dumps({"version": STASH_VERSION, "domains": domains}, sort_keys=True), db.now_iso()),
    )
    for entry in domains:
        SiteRow(conn, entry["pattern"], entry["kind"]).give_back()


def _restore(conn: sqlite3.Connection, key: str) -> None:
    row = conn.execute("SELECT data FROM integration_stash WHERE integration = ?", (key,)).fetchone()
    if row is None:
        return
    for entry in json.loads(row["data"])["domains"]:
        if conn.execute("SELECT 1 FROM domains WHERE pattern = ?", (entry["pattern"],)).fetchone():
            _restore_over_a_live_row(conn, key, entry)
            continue
        domain_id = conn.execute(
            f"INSERT INTO domains ({', '.join(_DOMAIN_COLUMNS)}) VALUES ({', '.join('?' for _ in _DOMAIN_COLUMNS)})",
            [entry[column] for column in _DOMAIN_COLUMNS],
        ).lastrowid
        conn.executemany(
            "INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
            [(domain_id, pattern) for pattern in entry["paths"]],
        )
        for table, column, target, name in _ASSIGNMENTS:
            # Someone renamed or removed since is skipped.
            conn.executemany(
                f"INSERT OR IGNORE INTO {table} ({column}, domain_id) SELECT id, ? FROM {target} WHERE {name} = ?",
                [(domain_id, value) for value in entry.get(target, [])],
            )
    conn.execute("DELETE FROM integration_stash WHERE integration = ?", (key,))


def _restore_over_a_live_row(conn: sqlite3.Connection, key: str, entry: dict) -> None:
    """The integration's own site is taken from the parent's rule. Any
    other live row stays as it is."""
    path_domain, _paths, _setting = _DEFAULT_PATHS.get(key, (None, (), None))
    site = SiteRow(conn, entry["pattern"], entry["kind"])

    if entry["pattern"] == path_domain and not site.is_taken():
        site.replace_paths(site.take(entry["mode"], entry["note"]), entry["paths"])


def _ensure_defaults(conn: sqlite3.Connection, key: str) -> None:
    """Every default domain row exists, without touching what an admin
    edited (mode, note) or the parent's own rule for a site the player
    needs. The integration's own site is always its row: a parent's rule
    for it is set aside. Path rules: only the ones this
    install has not been given before, so a rule the admin deleted stays
    deleted and a rule added in a later release arrives once (internal #63). A
    retired rule this install was given is removed once, so one the admin
    adds again later stays (internal #463)."""
    path_domain, paths, record_setting = _DEFAULT_PATHS.get(key, (None, (), None))
    had_path_domain = False
    for row in _DEFAULT_DOMAINS[key]():
        site = SiteRow(conn, row["pattern"], row["kind"])
        if row["pattern"] == path_domain:
            had_path_domain = site.is_taken()
        elif not site.is_free():
            continue
        if not site.is_taken():
            site.take(row["mode"], row["note"])
    if path_domain is None:
        return
    recorded = db.get_setting(conn, record_setting)
    if not had_path_domain:
        given = set()  # a new row gets every rule, whatever was recorded for an earlier one
    elif recorded is not None:
        given = set(json.loads(recorded))
    else:
        # A row from before records were kept already has every rule, retired ones included.
        given = set(paths) | set(_RETIRED_PATHS.get(key, ()))
    domain_id = conn.execute("SELECT id FROM domains WHERE pattern = ?", (path_domain,)).fetchone()["id"]
    retired = given & set(_RETIRED_PATHS.get(key, ()))
    conn.executemany(
        "DELETE FROM domain_paths WHERE domain_id = ? AND pattern = ?",
        [(domain_id, pattern) for pattern in retired],
    )
    given -= retired
    conn.executemany(
        "INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
        [(domain_id, pattern) for pattern in paths if pattern not in given],
    )
    db.set_setting(conn, record_setting, json.dumps(sorted(given | set(paths))))
