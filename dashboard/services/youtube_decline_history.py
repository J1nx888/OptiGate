"""What a parent declined in the last month, for the Requests card (GH
#170): a request for something declined before says so, for whom, and
why. Information only; nothing here refuses a request.
"""
from __future__ import annotations

import sqlite3

import db
from services.timefmt import iso_utc

# Matches how long the sync keeps answered requests (controller/yt_sync.py
# HISTORY_DAYS). Counted here too, because that prune only runs with the
# controller.
MEMORY_DAYS = 30


class DeclineHistory:
    """The recent declines, read once, answering for any pending request."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        cutoff = db.iso_secs_ago(MEMORY_DAYS * 24 * 60 * 60)

        # Oldest first, so the last row seen for a person is their latest.
        self._declines = conn.execute(
            "SELECT q.kind, q.target_id, q.user_id, q.device_id, q.parent_note, q.decided_at, "
            "q.declined_by_block, u.display_name AS user_name, COALESCE(d.label, d.mac_address) AS device_name "
            "FROM yt_requests q LEFT JOIN users u ON u.id = q.user_id LEFT JOIN devices d ON d.id = q.device_id "
            "WHERE q.status = 'declined' AND q.decided_at >= ? ORDER BY q.decided_at, q.id",
            (cutoff,),
        ).fetchall()

    def for_request(self, request: sqlite3.Row) -> dict | None:
        """Earlier declines of what `request` asks for, and (for a video)
        of its channel; None when there are none."""
        item = self._by_person(request["kind"], request["target_id"], request)

        channel = []
        if request["kind"] == "video" and request["channel_id"]:
            channel = self._by_person("channel", request["channel_id"], request)

        if not item and not channel:
            return None

        return {"item": item, "channel": channel}

    def _by_person(self, kind: str, target_id: str, request: sqlite3.Row) -> list[dict]:
        people: dict[tuple, dict] = {}

        for decline in self._declines:
            if (decline["kind"], decline["target_id"]) != (kind, target_id):
                continue

            person = (decline["user_id"], decline["device_id"])
            entry = people.setdefault(person, {
                "name": decline["user_name"] or decline["device_name"] or "?",
                "same_requester": person == (request["user_id"], request["device_id"]),
                "count": 0,
                "note": None,
            })
            entry["count"] += 1
            entry["last_declined_at"] = iso_utc(decline["decided_at"])
            entry["automatic"] = bool(decline["declined_by_block"])
            entry["note"] = decline["parent_note"] or entry["note"]

        # The person asking now first, then the most recent.
        latest_first = sorted(people.values(), key=lambda entry: entry["last_declined_at"], reverse=True)
        return sorted(latest_first, key=lambda entry: not entry["same_requester"])
