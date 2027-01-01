#!/usr/bin/env python3
"""What a parent newly approved for a person: the Kids Dashboard's "New
for you" list and its tile badges (internal #224, the internal design notes).

One table and one way to write it, shared by every integration. Each
integration calls record() from the place it grants access, with only
the people who did not have the thing before; none of them owns the
table. Reading goes through the integration registry, so an integration
or person switched off is neither shown nor counted, and what was unseen
comes back when it is switched on again.

This changes nothing a device may reach: it is only a list. Stdlib only,
like the rest of common/.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Iterable
from urllib.parse import urlsplit

import db
import integration_registry


class IntegrationNews:
    """One person's "New for you" list."""

    # Seen entries stay this long after they were approved, then go.
    KEEP = timedelta(days=30)
    LIMIT = 50
    MAX_TITLE = 300
    MAX_NOTE = 500

    def __init__(self, conn: sqlite3.Connection, user_id: int | None, now: datetime | None = None) -> None:
        self._conn = conn
        self._user_id = user_id
        self._now = now or datetime.now(timezone.utc)

    # ---- writing (called by each integration's grant paths) ----

    @classmethod
    def record(cls, conn: sqlite3.Connection, integration: str, user_ids: Iterable[int], kind: str,
               target_id: str, title: str, thumbnail_url: str | None = None, note: str | None = None) -> None:
        """Tell each of `user_ids` that `target_id` is now theirs. Pass only
        the people newly given access. Runs inside the caller's write; an
        unknown integration raises KeyError."""
        entry = integration_registry.get(integration)
        people = sorted(set(user_ids))

        if not people:
            return

        stamp = db.now_iso()
        picture = cls._picture(entry, thumbnail_url)

        conn.executemany(
            "INSERT INTO integration_news (integration, user_id, kind, target_id, title, thumbnail_url, note, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (integration, user_id, kind, target_id) DO UPDATE SET title = excluded.title, "
            "thumbnail_url = excluded.thumbnail_url, note = excluded.note, created_at = excluded.created_at, "
            "seen_at = NULL",
            [(entry.key, user_id, kind, target_id, (title or target_id)[:cls.MAX_TITLE], picture,
              cls._clip(note, cls.MAX_NOTE), stamp) for user_id in people],
        )

    @classmethod
    def add_note(cls, conn: sqlite3.Connection, integration: str, user_id: int | None, kind: str,
                 target_id: str, note: str | None) -> None:
        """The parent's note on an answered request, on the asker's own
        unseen entry only: nobody else is shown it."""
        if user_id is None or not note:
            return

        conn.execute(
            "UPDATE integration_news SET note = ? WHERE integration = ? AND user_id = ? AND kind = ? "
            "AND target_id = ? AND seen_at IS NULL",
            (cls._clip(note, cls.MAX_NOTE), integration_registry.get(integration).key, user_id, kind, target_id),
        )

    @classmethod
    def retitle(cls, conn: sqlite3.Connection, integration: str, kind: str, target_id: str, title: str) -> None:
        """A parent renamed an approved thing: its entries follow, and a
        seen one stays seen. Runs inside the caller's write."""
        conn.execute(
            "UPDATE integration_news SET title = ? WHERE integration = ? AND kind = ? AND target_id = ?",
            (title[:cls.MAX_TITLE], integration_registry.get(integration).key, kind, target_id),
        )

    @staticmethod
    def _clip(text: str | None, limit: int) -> str | None:
        return text[:limit] if text else None

    @staticmethod
    def _picture(entry: integration_registry.Integration, url: str | None) -> str | None:
        """Only an https picture from one of the integration's own hosts."""
        if not url:
            return None

        parts = urlsplit(url)

        return url if parts.scheme == "https" and parts.hostname in entry.image_hosts else None

    # ---- reading ----

    def _shown(self) -> list[str]:
        """The integrations switched on for this person."""
        return [entry.key for entry in integration_registry.all_integrations()
                if integration_registry.enabled_for_user(self._conn, entry.key, self._user_id)]

    def _rows(self) -> list[sqlite3.Row]:
        shown = self._shown()

        if not shown:
            return []

        marks = ",".join("?" * len(shown))

        return self._conn.execute(
            f"SELECT * FROM integration_news WHERE user_id = ? AND integration IN ({marks}) "
            "AND (seen_at IS NULL OR created_at >= ?) ORDER BY created_at DESC, id DESC LIMIT ?",
            (self._user_id, *shown, self._cutoff(), self.LIMIT),
        ).fetchall()

    def _cutoff(self) -> str:
        return (self._now - self.KEEP).strftime("%Y-%m-%dT%H:%M:%SZ")

    def items(self) -> list[dict]:
        """The list, newest first, in the shape every frontend draws."""
        return [self._item_json(row) for row in self._rows()]

    @staticmethod
    def _item_json(row: sqlite3.Row) -> dict:
        entry = integration_registry.get(row["integration"])
        link = entry.item_url(row["kind"], row["target_id"])

        return {
            "id": row["id"],
            "integration": entry.key,
            "service": entry.name,
            "kind": row["kind"],
            "target_id": row["target_id"],
            "title": row["title"],
            "thumbnail_url": row["thumbnail_url"],
            "note": row["note"],
            "created_at": row["created_at"],
            "seen": row["seen_at"] is not None,
            "link": link,
            "external": link is not None and not link.startswith("/"),
        }

    def unseen_counts(self) -> dict[str, int]:
        """Unseen entries per switched-on integration (none are left out
        as zero: a missing key means none)."""
        counts: dict[str, int] = {}

        for row in self._rows():
            if row["seen_at"] is None:
                counts[row["integration"]] = counts.get(row["integration"], 0) + 1

        return counts

    # ---- the child's own actions ----

    def mark_seen(self) -> None:
        """The child opened the list: everything shown is now seen. What
        a switched-off integration holds stays unseen."""
        shown = self._shown()

        if self._user_id is None or not shown:
            return

        marks = ",".join("?" * len(shown))

        with db.transaction(self._conn):
            self._conn.execute(
                f"UPDATE integration_news SET seen_at = ? WHERE user_id = ? AND integration IN ({marks}) "
                "AND seen_at IS NULL",
                (db.now_iso(), self._user_id, *shown),
            )
            self._prune()

    def clear(self) -> None:
        """The child's Clear: everything shown goes."""
        shown = self._shown()

        if self._user_id is None or not shown:
            return

        marks = ",".join("?" * len(shown))

        with db.transaction(self._conn):
            self._conn.execute(
                f"DELETE FROM integration_news WHERE user_id = ? AND integration IN ({marks})",
                (self._user_id, *shown),
            )

    def _prune(self) -> None:
        self._conn.execute(
            "DELETE FROM integration_news WHERE seen_at IS NOT NULL AND created_at < ?", (self._cutoff(),)
        )
