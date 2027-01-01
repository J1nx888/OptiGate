"""Who a curated integration's approval is for: everyone, a person, a
group or one device -- the same four axes as
matching.device_domain_reason(). Shared by every curated integration;
each one describes its own table family once and gets the same checks.

An approval kind (YouTube's "channel" and "video") has a root table with
an `everyone` column and three scope tables keyed by the same column:

    root    (key, everyone, ...)
    users   (key, user_id)
    groups  (key, group_id)
    devices (key, device_id)

Table names come from code, never from a request, so they are formatted
into the SQL; every value is a parameter."""
from __future__ import annotations

import sqlite3
from typing import Mapping, NamedTuple


class ScopeTables(NamedTuple):
    """One approval kind's tables. A tuple, so callers that write
    approvals can unpack it: root, key, users, groups, devices."""
    root: str
    key: str
    users: str
    groups: str
    devices: str


def _identity(device: sqlite3.Row) -> tuple[int, int, int]:
    """(user_id, group_id, device_id) with -1 for "none" -- never a real
    rowid, so a NULL axis matches no scope row."""
    return (
        device["user_id"] if device["user_id"] is not None else -1,
        device["group_id"] if device["group_id"] is not None else -1,
        device["id"] if device["id"] is not None else -1,
    )


class CuratedScope:
    """The approval checks over one integration's table family, keyed by
    approval kind. An unknown kind raises KeyError."""

    def __init__(self, kinds: Mapping[str, ScopeTables]) -> None:
        self._kinds = dict(kinds)

    def tables(self, kind: str) -> ScopeTables:
        return self._kinds[kind]

    def approved_for(self, conn: sqlite3.Connection, kind: str, target_id: str, device: sqlite3.Row) -> bool:
        """Whether one target of this kind is approved for this device:
        for everyone, its user, its group, or the device itself."""
        root, key, users_t, groups_t, devices_t = self._kinds[kind]
        user_id, group_id, device_id = _identity(device)
        row = conn.execute(
            f"SELECT 1 FROM {root} r WHERE r.{key} = ? AND (r.everyone = 1 "
            f"OR EXISTS (SELECT 1 FROM {users_t} WHERE {key} = r.{key} AND user_id = ?) "
            f"OR EXISTS (SELECT 1 FROM {groups_t} WHERE {key} = r.{key} AND group_id = ?) "
            f"OR EXISTS (SELECT 1 FROM {devices_t} WHERE {key} = r.{key} AND device_id = ?))",
            (target_id, user_id, group_id, device_id),
        ).fetchone()
        return row is not None

    def approved_ids(self, conn: sqlite3.Connection, kind: str, device: sqlite3.Row) -> set[str]:
        """Every target id of this kind approved for this device."""
        root, key, users_t, groups_t, devices_t = self._kinds[kind]
        user_id, group_id, device_id = _identity(device)
        rows = conn.execute(
            f"SELECT {key} FROM {root} WHERE everyone = 1 "
            f"UNION SELECT {key} FROM {users_t} WHERE user_id = ? "
            f"UNION SELECT {key} FROM {groups_t} WHERE group_id = ? "
            f"UNION SELECT {key} FROM {devices_t} WHERE device_id = ?",
            (user_id, group_id, device_id),
        ).fetchall()
        return {row[0] for row in rows}
