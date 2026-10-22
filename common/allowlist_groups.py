"""Global Allow groups (internal #27): a named set of `adguard_allowlist`
entries for one app or purpose, owning who the whole set applies to.

Write-through by design: a group's scope (`allowlist_groups.is_global`
plus its user_/group_/device_allowlist_groups rows) is copied into every
member's own `is_global` and user_/group_/device_adguard_allowlist rows
whenever either changes. Enforcement -- matching.device_allowlist_reason()
and controller/adguard_sync.py -- keeps reading the per-entry rows it
always has, so grouping can't change what gets allowed except through the
same rows an admin could already set by hand. The dashboard doesn't offer
per-entry scope editing for a grouped entry, so the copies can't drift.

Every function here leaves committing to the caller, so a route can make
its whole change in one transaction."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import db

_SCOPE_TABLES = (
    # (column, per-entry table, per-group table, the table column points at)
    ("user_id", "user_adguard_allowlist", "user_allowlist_groups", "users"),
    ("group_id", "group_adguard_allowlist", "group_allowlist_groups", "groups"),
    ("device_id", "device_adguard_allowlist", "device_allowlist_groups", "devices"),
)


@dataclass(frozen=True)
class Scope:
    is_global: bool
    user_ids: frozenset = frozenset()
    group_ids: frozenset = frozenset()
    device_ids: frozenset = frozenset()


def group_scope(conn: sqlite3.Connection, group_id: int) -> Scope:
    row = conn.execute("SELECT is_global FROM allowlist_groups WHERE id = ?", (group_id,)).fetchone()
    ids = [
        frozenset(r[0] for r in conn.execute(
            f"SELECT {column} FROM {group_table} WHERE allowlist_group_id = ?", (group_id,)
        ))
        for column, _, group_table, _ in _SCOPE_TABLES
    ]
    return Scope(bool(row[0]), *ids)


def entry_scope(conn: sqlite3.Connection, allowlist_id: int) -> Scope:
    """One entry's own "applies to", as stored on it."""
    row = conn.execute("SELECT is_global FROM adguard_allowlist WHERE id = ?", (allowlist_id,)).fetchone()
    ids = [
        frozenset(r[0] for r in conn.execute(
            f"SELECT {column} FROM {entry_table} WHERE allowlist_id = ?", (allowlist_id,)
        ))
        for column, entry_table, _, _ in _SCOPE_TABLES
    ]
    return Scope(bool(row[0]), *ids)


def _grant(conn, table: str, column: str, key_column: str, key: int, target_table: str, target_id: int) -> None:
    # Skips a user/group/device that no longer exists (deleted in another
    # tab since the form loaded): INSERT OR IGNORE doesn't cover foreign
    # key failures, which would otherwise fail the whole change.
    conn.execute(
        f"INSERT OR IGNORE INTO {table} ({column}, {key_column}) "
        f"SELECT ?, ? WHERE EXISTS (SELECT 1 FROM {target_table} WHERE id = ?)",
        (target_id, key, target_id),
    )


def write_entry_scope(conn: sqlite3.Connection, allowlist_id: int, scope: Scope) -> None:
    """Replaces one entry's own "applies to" -- the rows enforcement reads."""
    conn.execute("UPDATE adguard_allowlist SET is_global = ? WHERE id = ?", (int(scope.is_global), allowlist_id))
    for (column, entry_table, _, target), ids in zip(_SCOPE_TABLES, (scope.user_ids, scope.group_ids, scope.device_ids)):
        conn.execute(f"DELETE FROM {entry_table} WHERE allowlist_id = ?", (allowlist_id,))
        for target_id in ids:
            _grant(conn, entry_table, column, "allowlist_id", allowlist_id, target, target_id)


def set_group_scope(conn: sqlite3.Connection, group_id: int, scope: Scope) -> int:
    """Replaces the group's scope and copies it onto every member.
    Returns the number of members updated."""
    conn.execute("UPDATE allowlist_groups SET is_global = ? WHERE id = ?", (int(scope.is_global), group_id))
    for (column, _, group_table, target), ids in zip(_SCOPE_TABLES, (scope.user_ids, scope.group_ids, scope.device_ids)):
        conn.execute(f"DELETE FROM {group_table} WHERE allowlist_group_id = ?", (group_id,))
        for target_id in ids:
            _grant(conn, group_table, column, "allowlist_group_id", group_id, target, target_id)
    # Members copy what was actually stored, so both sides skip the same
    # vanished ids.
    stored = group_scope(conn, group_id)
    members = member_ids(conn, group_id)
    for allowlist_id in members:
        write_entry_scope(conn, allowlist_id, stored)
    return len(members)


def create_group(conn: sqlite3.Connection, name: str, scope: Scope) -> int:
    """Creates a group (names are unique, case-insensitively -- callers
    check with find_group() first) and returns its id."""
    cur = conn.execute(
        "INSERT INTO allowlist_groups (name, is_global, created_at) VALUES (?, ?, ?)",
        (name, int(scope.is_global), db.now_iso()),
    )
    set_group_scope(conn, cur.lastrowid, scope)
    return cur.lastrowid


def find_group(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM allowlist_groups WHERE name = ?", (name.strip(),)).fetchone()


def member_ids(conn: sqlite3.Connection, group_id: int) -> list[int]:
    return [
        r[0] for r in conn.execute("SELECT id FROM adguard_allowlist WHERE allowlist_group_id = ? ORDER BY id", (group_id,))
    ]


def add_to_group(conn: sqlite3.Connection, allowlist_id: int, group_id: int) -> None:
    """Puts an entry in a group; it takes on the group's scope."""
    conn.execute("UPDATE adguard_allowlist SET allowlist_group_id = ? WHERE id = ?", (group_id, allowlist_id))
    write_entry_scope(conn, allowlist_id, group_scope(conn, group_id))


def remove_from_group(conn: sqlite3.Connection, allowlist_id: int) -> None:
    """Takes an entry out of its group. It keeps the scope it had, now
    as its own, editable per entry again."""
    conn.execute("UPDATE adguard_allowlist SET allowlist_group_id = NULL WHERE id = ?", (allowlist_id,))


def delete_group_and_entries(conn: sqlite3.Connection, group_id: int) -> int:
    """Deletes the group and every domain in it. Returns how many domains
    were deleted."""
    count = conn.execute("DELETE FROM adguard_allowlist WHERE allowlist_group_id = ?", (group_id,)).rowcount
    conn.execute("DELETE FROM allowlist_groups WHERE id = ?", (group_id,))
    return count
