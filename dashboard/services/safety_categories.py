"""Which of safety scanning's categories a parent wants to hear of, per
managed phone (internal #534 step 3, the internal design notes 5; owner,
2026-11-30). Every category starts at `push`. `list` keeps its alerts in
the portal, with no push and no banner. `off` goes to the phone, which
then raises none; the box drops one that comes anyway. They change what a
parent is told, never which path a picture takes.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable

import db
import system_events
from services.device_label import DeviceLabel
from services.phone_safety import EVENT_SOURCE, PhoneSafety
from services.result import Notice, ServiceError

PUSH, LIST, OFF = "push", "list", "off"

# The loudest first.
HANDLINGS = (PUSH, LIST, OFF)

# The most serious first.
CATEGORIES = ("self_harm", "nudity", "sexual_talk", "grooming", "violence", "bullying", "weapons", "drugs", "profanity")

# What a picture's words can be flagged for: nudity is only ever seen.
OF_WORDS = tuple(category for category in CATEGORIES if category != "nudity")

# Possible sexual content in a picture can be made quieter, never turned off.
NEVER_OFF = ("nudity",)

_SET_TO = {PUSH: "to push", LIST: "to be listed only", OFF: "off"}


class SafetyCategories:
    """A parent's choice per category, and what it means for an alert and for the phone."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, category: str, handling: str, viewer: str) -> Notice:
        """Wakes the phone when what it may raise changes; the same choice again changes nothing."""
        if category not in CATEGORIES or handling not in HANDLINGS:
            raise ServiceError("managed.safety.bad_category", "That isn't a category, or a way to handle one.", status=400)
        if handling == OFF and category in NEVER_OFF:
            raise ServiceError("managed.safety.category_never_off",
                               "Possible sexual content in pictures can be listed only, but not turned off.", status=400)

        managed_id = self._managed(device_id)
        if managed_id is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        before = self._choices(managed_id).get(category, PUSH)
        if before != handling:
            self._keep(managed_id, category, handling)
            if OFF in (before, handling):
                PhoneSafety(self._conn).changed(managed_id)
            label = DeviceLabel(self._conn).of(device_id)
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"{viewer} set {label}'s safety alerts for {category.replace('_', ' ')} "
                                    f"{_SET_TO[handling]}.")
        return Notice("managed.safety.category_set", "Saved.")

    def status(self, device_id: int) -> list[dict]:
        """For the device page: every category, the most serious first."""
        managed_id = self._managed(device_id)
        choices = {} if managed_id is None else self._choices(managed_id)
        return [{"category": category, "handling": choices.get(category, PUSH)} for category in CATEGORIES]

    def policy(self, managed_id: int) -> dict:
        """What the phone applies: the categories it must not raise."""
        choices = self._choices(managed_id)
        return {"safety_off": [category for category in CATEGORIES if choices.get(category) == OFF]}

    def handling(self, managed_id: int, categories: Iterable[str]) -> str:
        """The loudest of these categories' choices; one the box doesn't know pushes."""
        choices = self._choices(managed_id)
        return min((choices.get(category, PUSH) for category in categories), key=HANDLINGS.index)

    def _keep(self, managed_id: int, category: str, handling: str) -> None:
        with db.transaction(self._conn):
            self._conn.execute(
                "INSERT INTO managed_safety_categories (managed_device_id, category, handling) VALUES (?, ?, ?) "
                "ON CONFLICT(managed_device_id, category) DO UPDATE SET handling = excluded.handling",
                (managed_id, category, handling),
            )

    def _choices(self, managed_id: int) -> dict[str, str]:
        rows = self._conn.execute(
            "SELECT category, handling FROM managed_safety_categories WHERE managed_device_id = ?", (managed_id,),
        ).fetchall()
        return {row["category"]: row["handling"] for row in rows}

    def _managed(self, device_id: int) -> int | None:
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        return None if row is None else row["id"]
