"""The children right now (internal #771): Home's cards, the list of children and
each child's own page."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from services.pauses import Pauses
from services.presence import Presence
from services.schedule_reach import Target, TargetNow
from services.screen_limits import HouseholdDay, PhoneUsage, ScreenLimits
from services.screen_time_off import ScreenTimeOff


class ChildCards:
    """Each person: what is in effect, their phone time, and their pause."""

    _PEOPLE = "SELECT id, display_name FROM users "
    _MOST_USED = 3

    def __init__(self, conn: sqlite3.Connection, now: datetime) -> None:
        self._conn = conn
        self._now = now
        self._limits = ScreenLimits(conn, now=now)
        self._pauses = Pauses(conn)
        self._bedtime_off = ScreenTimeOff(conn)

    def all(self) -> list[dict]:
        phones = self._phones()
        people = self._conn.execute(self._PEOPLE + "ORDER BY display_name COLLATE NOCASE").fetchall()
        return [self._card(person, phones.get(person["id"])) for person in people]

    def one(self, user_id: int) -> dict:
        """An existing person's card, with what their own page adds: the
        schedule that follows and the apps they used most today."""
        person = self._conn.execute(self._PEOPLE + "WHERE id = ?", (user_id,)).fetchone()
        today = HouseholdDay(self._conn, self._now).today()
        return {
            **self._card(person, self._phones().get(user_id)),
            "then": TargetNow(self._conn, Target.person(self._conn, user_id), self._now).then(),
            "most_used": PhoneUsage(self._conn).most_used(user_id, today, self._MOST_USED),
        }

    def _card(self, person: sqlite3.Row, phone: int | None) -> dict:
        return {
            "id": person["id"],
            "name": person["display_name"],
            "pause": self._pauses.of_person(person["id"]),
            "schedules": TargetNow(self._conn, Target.person(self._conn, person["id"]), self._now).all(),
            # Their managed phones where a parent turned bedtime and downtime
            # off on the phone itself: the schedules don't hold those.
            "phones_screen_time_off": self._bedtime_off.for_person(person["id"]),
            # A managed phone that takes "more time" for the person, and
            # today's use on all of theirs. Null without one: nothing counts it.
            "phone_id": phone,
            "today": self._limits.today(phone) if phone is not None else None,
        }

    def _phones(self) -> dict[int, int]:
        rows = self._conn.execute(
            "SELECT d.user_id, MIN(d.id) AS device_id FROM managed_devices m JOIN devices d ON d.id = m.device_id "
            "WHERE d.user_id IS NOT NULL GROUP BY d.user_id",
        )
        return {row["user_id"]: row["device_id"] for row in rows}


class ChildDevices:
    """A person's devices: which are online, and when the others last were."""

    _SEEN = (
        "m.heartbeat_at, "
        "(SELECT MAX(b.last_seen_at) FROM device_bindings b WHERE b.mac_address = d.mac_address) AS network_seen_at "
        "FROM devices d LEFT JOIN managed_devices m ON m.device_id = d.id "
    )

    def __init__(self, conn: sqlite3.Connection, now: datetime) -> None:
        self._conn = conn
        self._presence = Presence(now)
        self._pauses = Pauses(conn)

    def of(self, user_id: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT d.id, d.user_id, d.mac_address, d.label, d.ignored, d.quarantined_at, d.is_authenticated, d.bypass_login, "
            "m.id IS NOT NULL AS has_app, m.heartbeat, " + self._SEEN +
            "WHERE d.user_id = ? ORDER BY d.label IS NULL, d.label, d.mac_address", (user_id,),
        )
        return [self._json(row) for row in rows]

    def counts(self) -> dict[int, dict[str, int]]:
        """How many devices each person has and how many are online, by
        person; no entry for someone without any."""
        counts: dict[int, dict[str, int]] = {}
        for row in self._conn.execute("SELECT d.user_id, " + self._SEEN + "WHERE d.user_id IS NOT NULL"):
            theirs = counts.setdefault(row["user_id"], {"device_count": 0, "online_count": 0})
            theirs["device_count"] += 1
            theirs["online_count"] += self._seen(row)["online"]
        return counts

    def _json(self, row: sqlite3.Row) -> dict:
        pause = self._pauses.of_device(row, group_ignored=False)
        return {
            "id": row["id"], "mac_address": row["mac_address"], "label": row["label"],
            "ignored": bool(row["ignored"]), "pause": pause.to_json() if pause else None,
            "pending": not (row["ignored"] or row["is_authenticated"] or row["bypass_login"]),
            "has_app": bool(row["has_app"]),
            **self._seen(row),
            # An old reading says nothing about the battery now.
            "battery_percent": json.loads(row["heartbeat"]).get("battery_percent")
            if row["heartbeat"] and self._presence.is_recent(row["heartbeat_at"]) else None,
        }

    def _seen(self, row: sqlite3.Row) -> dict:
        return self._presence.of(row["heartbeat_at"], row["network_seen_at"])


class ChildrenList:
    """The Children page: each child's card, and how many devices they have."""

    _NO_DEVICES = {"device_count": 0, "online_count": 0}

    def __init__(self, conn: sqlite3.Connection, now: datetime) -> None:
        self._cards = ChildCards(conn, now)
        self._devices = ChildDevices(conn, now)

    def all(self) -> list[dict]:
        counts = self._devices.counts()
        return [{**card, **counts.get(card["id"], self._NO_DEVICES)} for card in self._cards.all()]
