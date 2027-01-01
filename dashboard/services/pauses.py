"""Whose pause holds a device (internal #771): the one answer behind the child,
device and group pages, the kids' pages and the site checker.

controller/policy_state.py enforces the same: a filtered device is held by
the whole house's pause, its child's or its own. Pausing a child or the
house also sets the device's own mark, so that mark alone doesn't say whose
pause it is; the widest one that holds is named.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

import db
from services.result import Notice, chain
from services.timefmt import iso_utc

HOUSE = "house"
PERSON = "person"
DEVICE = "device"


@dataclass(frozen=True)
class Pause:
    """Who or what is paused, and since when (as stored)."""

    by: str
    since: str

    def to_json(self) -> dict:
        return {"by": self.by, "since": iso_utc(self.since)}


class Pauses:
    """Every pause in force when it is made."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._house_since = db.get_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, "")
        self._exempt_id = db.get_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, "")
        self._people = {
            row["id"]: row["paused_at"]
            for row in conn.execute("SELECT id, paused_at FROM users WHERE paused_at IS NOT NULL")
        }

    def of_device(self, device: sqlite3.Row, group_ignored: bool) -> Pause | None:
        """`device` needs id, user_id, ignored and quarantined_at. One that
        isn't filtered is never held (internal #77)."""
        if device["ignored"] or group_ignored:
            return None
        if self._house_since and str(device["id"]) != self._exempt_id:
            return Pause(HOUSE, self._house_since)
        if device["user_id"] in self._people:
            return Pause(PERSON, self._people[device["user_id"]])
        if device["quarantined_at"]:
            return Pause(DEVICE, device["quarantined_at"])
        return None

    def of_person(self, user_id: int) -> dict:
        devices = self._conn.execute(
            "SELECT id, user_id, ignored, quarantined_at FROM devices WHERE user_id = ? AND ignored = 0", (user_id,)
        ).fetchall()
        paused_at = self._people.get(user_id)
        return self._together(devices, False, Pause(PERSON, paused_at) if paused_at else None)

    def of_group(self, group_id: int, group_ignored: bool) -> dict:
        devices = self._conn.execute(
            "SELECT id, user_id, ignored, quarantined_at FROM devices WHERE group_id = ? AND ignored = 0", (group_id,)
        ).fetchall()
        return self._together(devices, group_ignored, None)

    def _together(self, devices: list[sqlite3.Row], group_ignored: bool, own: Pause | None) -> dict:
        """The pause of all of them, if there is one, and how many are held.
        `own` is the pause of whoever they belong to, which also holds a
        device that joins later, as the house's does."""
        held = [pause for pause in (self.of_device(device, group_ignored) for device in devices) if pause]
        whole = own
        if self._house_since and not group_ignored and (not devices or any(pause.by == HOUSE for pause in held)):
            whole = Pause(HOUSE, self._house_since)
        elif own is None and held and len(held) == len(devices):
            whole = max(held, key=lambda pause: pause.since)

        return {
            **(whole.to_json() if whole else {"by": None, "since": None}),
            "device_count": len(devices), "paused_count": len(held),
        }

    def after_resuming(self, resumed: Notice, device_ids: Iterable[int]) -> Notice:
        """`resumed`, with what still holds some of the devices: only their
        own pause was ended."""
        ids = list(device_ids)
        rows = self._conn.execute(
            "SELECT d.id, d.user_id, d.ignored, d.quarantined_at, COALESCE(g.ignored, 0) AS group_ignored "
            f"FROM devices d LEFT JOIN groups g ON g.id = d.group_id WHERE d.id IN ({','.join('?' * len(ids))})", ids
        )
        still = {pause.by for pause in (self.of_device(row, bool(row["group_ignored"])) for row in rows) if pause}
        if HOUSE in still:
            return chain(resumed, [Notice("pauses.house_holds", " The whole house is still paused.", level="warning")])
        if PERSON in still:
            return chain(resumed, [Notice("pauses.child_holds", " Their child is still paused, so they stay offline.",
                                          level="warning")])
        return resumed
