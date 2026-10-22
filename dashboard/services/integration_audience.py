"""A child's own removals from their Kids Dashboard list, and the parent's
"Nobody is watching these" card, for an integration whose approvals are
one row per person and thing (internal #226, the internal design notes).

YouTube keeps its own (services/youtube_audience.py, yt_user_removed);
every other integration shares `integration_removed` and
`integration_unwatched` through this class, with the same meaning:

- A removal is a tidy-up, not a restriction. The approval, anyone else's
  list and what a device may reach are unchanged.
- An approval is unwatched when no switched-on person still has it on
  their list: everyone it is approved for removed it, or it is approved
  for nobody who is switched on. "Keep" hides it for REMIND_DAYS.
- A removal of something the person no longer has is dropped, so
  approving it again starts clean.
- Nothing is written while the household switch is off: nobody is
  watching anything then, and that says nothing about what is wanted.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

import db
import integration_registry
from services.result import Notice, ServiceError
from services.timefmt import iso_utc


@dataclass(frozen=True)
class PersonApprovals:
    """Where an integration keeps who has what. `sql` returns `user_id`,
    `target_id` and `title`, one row per person and approved thing."""

    integration: str
    kind: str
    sql: str


class IntegrationAudience:
    """The removals and the unwatched list of one integration's approvals."""

    REMIND_DAYS = 30

    def __init__(self, conn: sqlite3.Connection, approvals: PersonApprovals, now: datetime | None = None) -> None:
        integration_registry.get(approvals.integration)

        self._conn = conn
        self._approvals = approvals
        self._now = now or datetime.now(timezone.utc)

    # ---- one person's own removals ----

    def removed_ids(self, user_id: int | None) -> set[str]:
        if user_id is None:
            return set()

        return {row[0] for row in self._conn.execute(
            "SELECT target_id FROM integration_removed WHERE integration = ? AND user_id = ? AND kind = ?",
            (self._approvals.integration, user_id, self._approvals.kind),
        )}

    def remove(self, user_id: int | None, target_id: str) -> Notice:
        """Take one of the person's own approvals off their list."""
        if user_id is None or target_id not in self._holdings().get(user_id, {}):
            raise ServiceError("kids.approved.not_yours", "That isn't on your list.", status=404)

        with db.transaction(self._conn):
            self._conn.execute(
                "INSERT OR IGNORE INTO integration_removed (integration, user_id, kind, target_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (self._approvals.integration, user_id, self._approvals.kind, target_id, db.now_iso()),
            )
            self._apply(self._changes())

        return Notice("kids.approved.removed", "Removed from your list. You can put it back any time.")

    def put_back(self, user_id: int | None, target_id: str) -> Notice:
        with db.transaction(self._conn):
            self._conn.execute(
                "DELETE FROM integration_removed WHERE integration = ? AND user_id = ? AND kind = ? "
                "AND target_id = ?",
                (self._approvals.integration, user_id if user_id is not None else -1, self._approvals.kind,
                 target_id),
            )
            self._apply(self._changes())

        return Notice("kids.approved.put_back", "It's back on your list.")

    # ---- the parent's card ----

    def unwatched(self) -> list[dict]:
        """Every unwatched approval that was never kept, or was kept
        REMIND_DAYS or more ago (`reminder` true: raised again)."""
        self.reconcile()
        titles = {target_id: title for held in self._holdings().values() for target_id, title in held.items()}
        items = []

        for row in self._conn.execute(
            "SELECT * FROM integration_unwatched WHERE integration = ? AND kind = ? ORDER BY since, target_id",
            (self._approvals.integration, self._approvals.kind),
        ):
            kept_days = (self._now - self._parse(row["kept_at"])).days if row["kept_at"] else None

            if kept_days is not None and kept_days < self.REMIND_DAYS:
                continue

            items.append({
                "kind": row["kind"],
                "target_id": row["target_id"],
                "title": titles.get(row["target_id"], row["target_id"]),
                "since": iso_utc(row["since"]),
                "days": max(0, (self._now - self._parse(row["since"])).days),
                "reminder": kept_days is not None,
                "removed_by": [r[0] for r in self._conn.execute(
                    "SELECT u.display_name FROM integration_removed r JOIN users u ON u.id = r.user_id "
                    "WHERE r.integration = ? AND r.kind = ? AND r.target_id = ? "
                    "ORDER BY u.display_name COLLATE NOCASE",
                    (self._approvals.integration, self._approvals.kind, row["target_id"]))],
            })

        return items

    def keep(self, target_id: str) -> Notice:
        """The parent wants the approval kept: hide its row for REMIND_DAYS."""
        with db.transaction(self._conn):
            changed = self._conn.execute(
                "UPDATE integration_unwatched SET kept_at = ? WHERE integration = ? AND kind = ? AND target_id = ?",
                (self._stamp(), self._approvals.integration, self._approvals.kind, target_id),
            ).rowcount

        if not changed:
            raise ServiceError("integrations.unwatched.not_found", "That is no longer on the list.", status=404)

        return Notice("integrations.unwatched.kept",
                      "Kept. If nobody has it in {days} days, it will be listed again.", {"days": self.REMIND_DAYS})

    def reconcile(self) -> None:
        """Bring the tables in line with who has what, as one write of its
        own, taken only when something changed: the admin page calls this
        on every load."""
        changes = self._changes()

        if changes:
            with db.transaction(self._conn):
                self._apply(changes)

    # ---- who has what ----

    def _holdings(self) -> dict[int, dict[str, str]]:
        """Each person's approvals: {user_id: {target_id: title}}."""
        held: dict[int, dict[str, str]] = {}

        for row in self._conn.execute(self._approvals.sql):
            held.setdefault(row["user_id"], {})[row["target_id"]] = row["title"]

        return held

    def _changes(self) -> list[tuple[str, tuple]]:
        key, kind = self._approvals.integration, self._approvals.kind

        if not integration_registry.enabled(self._conn, key):
            return []

        holdings = self._holdings()
        switched_on = set(integration_registry.people_switched_on(self._conn, key))
        removed = self._conn.execute(
            "SELECT user_id, target_id FROM integration_removed WHERE integration = ? AND kind = ?", (key, kind)
        ).fetchall()
        changes: list[tuple[str, tuple]] = []

        for row in removed:
            if row["target_id"] not in holdings.get(row["user_id"], {}):
                changes.append(("DELETE FROM integration_removed WHERE integration = ? AND user_id = ? AND kind = ? "
                                "AND target_id = ?", (key, row["user_id"], kind, row["target_id"])))

        still_removed = {(row["user_id"], row["target_id"]) for row in removed}
        approved = {target_id for held in holdings.values() for target_id in held}
        watched = {
            target_id
            for user_id, held in holdings.items() if user_id in switched_on
            for target_id in held if (user_id, target_id) not in still_removed
        }
        unwatched = approved - watched
        known = {row[0] for row in self._conn.execute(
            "SELECT target_id FROM integration_unwatched WHERE integration = ? AND kind = ?", (key, kind))}

        for target_id in sorted(known - unwatched):
            changes.append(("DELETE FROM integration_unwatched WHERE integration = ? AND kind = ? AND target_id = ?",
                            (key, kind, target_id)))

        for target_id in sorted(unwatched - known):
            changes.append(("INSERT OR IGNORE INTO integration_unwatched (integration, kind, target_id, since) "
                            "VALUES (?, ?, ?, ?)", (key, kind, target_id, self._stamp())))

        return changes

    def _apply(self, changes: list[tuple[str, tuple]]) -> None:
        for sql, params in changes:
            self._conn.execute(sql, params)

    def _stamp(self) -> str:
        return self._now.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _parse(value: str) -> datetime:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
