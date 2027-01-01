"""Each approved channel's past broadcasts (internal #332 step 1; design
the internal design notes, "Keeping the list current").

A parent approves past broadcasts one by one or in bulk; this module
keeps the list they choose from. Daily, from the controller's poll
round (live.LivePoll.run_round), each approved channel's newest page of
past broadcasts is read from Helix (Get Videos, type=archive, at most
100) into tw_broadcasts:

  - a broadcast whose stream is still live isn't stored yet: approving
    it would approve what hasn't been streamed;
  - one that drops off that page is kept only while approved, and
    looked up by id to see whether Twitch still has it;
  - one Twitch no longer has is marked gone, and it and its approval are
    deleted a week later (prune()), so a refresh that went wrong can't
    wipe a parent's approvals at once: an approved one marked gone is
    looked up by id at each read until then;
  - an approval with no broadcast row (a restored backup) is looked up
    by id too.

Twitch's videos list has no category and no labels, which is why a
parent's approval stands in for them. Nothing about a channel that is
not approved is asked for or stored.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable

from og_integrations.twitch import pictures
from og_integrations.twitch.config import BLOCKED
from og_integrations.twitch.helix import HelixClient, HelixError
from og_integrations.twitch.labels import stored_labels

PAGE = 100  # past broadcasts per Get Videos call, Twitch's maximum
REFRESH_EVERY = timedelta(days=1)
# How long a gone broadcast and its approval are kept.
GONE_DAYS = 7
_ID = re.compile(r"\d{1,20}")
_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?")
_ISO = "%Y-%m-%dT%H:%M:%SZ"
# The longest description stored (step 7).
DESCRIPTION_MAX = 1000


def _iso(moment: datetime) -> str:
    return moment.strftime(_ISO)


def duration_seconds(text: Any) -> int | None:
    """Helix's duration ("3h8m33s", "19m56s", "45s") in seconds."""
    match = _DURATION.fullmatch(text) if isinstance(text, str) and text else None
    if match is None or not any(match.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _chunks(items: list[str], size: int = PAGE) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _broadcast(item: Any, channel_id: str) -> dict[str, Any] | None:
    """One Get Videos entry as a tw_broadcasts row, or None when it isn't
    a past broadcast of this channel or is malformed."""
    if not isinstance(item, dict) or item.get("type") != "archive" or item.get("user_id") != channel_id:
        return None
    video_id, created_at = item.get("id"), item.get("created_at")
    if not isinstance(video_id, str) or not _ID.fullmatch(video_id) or not isinstance(created_at, str):
        return None
    try:
        datetime.strptime(created_at, _ISO)
    except ValueError:
        return None
    title = item.get("title")
    stream_id = item.get("stream_id")
    thumbnail = item.get("thumbnail_url")
    description = item.get("description")
    return {
        "video_id": video_id,
        "channel_id": channel_id,
        "stream_id": stream_id if isinstance(stream_id, str) and stream_id else None,
        "title": title.strip()[:300] if isinstance(title, str) and title.strip() else "(no title)",
        "created_at": created_at,
        "duration_s": duration_seconds(item.get("duration")),
        "thumbnail_url": pictures.checked(thumbnail),
        "description": description.strip()[:DESCRIPTION_MAX] or None if isinstance(description, str) else None,
    }


class BroadcastList:
    """The past broadcasts of the approved channels, over one connection.
    refresh() raises HelixError when Twitch could not answer, after
    storing what did succeed; a channel whose answer is missing keeps
    its list and is asked about again at the next round."""

    def __init__(self, conn: sqlite3.Connection, client: HelixClient, now: Callable[[], datetime]) -> None:
        self.conn = conn
        self.client = client
        self.now = now

    def due(self) -> list[str]:
        """Approved channels not read in the last day."""
        cutoff = _iso(self.now() - REFRESH_EVERY)
        return [row[0] for row in self.conn.execute(
            "SELECT c.channel_id FROM tw_channels c LEFT JOIN tw_broadcast_reads r ON r.channel_id = c.channel_id "
            "WHERE r.read_at IS NULL OR r.read_at <= ? ORDER BY c.channel_id", (cutoff,))]

    def refresh(self, channel_ids: list[str] | None = None, *, purpose: str = "refresh") -> int:
        """Read each channel's newest page (the due ones by default).
        Returns how many broadcasts were stored or kept."""
        stored = 0
        first_error: HelixError | None = None
        for channel_id in self.due() if channel_ids is None else channel_ids:
            try:
                stored += self._refresh_channel(channel_id, purpose)
            except HelixError as exc:
                first_error = first_error or exc
        if first_error is not None:
            raise first_error
        return stored

    def _refresh_channel(self, channel_id: str, purpose: str) -> int:
        answer = self.client.get("videos", {"user_id": channel_id, "type": "archive", "first": PAGE},
                                 purpose=purpose)
        data = answer.get("data") if isinstance(answer.get("data"), list) else []
        listed = [row for row in (_broadcast(item, channel_id) for item in data) if row is not None]
        cursor = (answer.get("pagination") or {}).get("cursor") if isinstance(answer.get("pagination"), dict) \
            else None
        whole = not cursor and len(data) < PAGE  # the page is everything Twitch has
        oldest = min((row["created_at"] for row in listed), default=None)
        now = _iso(self.now())

        live_stream = self.conn.execute(
            "SELECT stream_id FROM tw_live WHERE channel_id = ? AND live = 1", (channel_id,)).fetchone()
        live_stream_id = live_stream[0] if live_stream else None
        listed = [row for row in listed if live_stream_id is None or row["stream_id"] != live_stream_id]
        for row in listed:
            self._store(row, now)

        listed_ids = {row["video_id"] for row in listed}
        approved = {row[0] for row in self.conn.execute(
            "SELECT video_id FROM tw_broadcast_approvals WHERE channel_id = ?", (channel_id,))}
        to_look_up = []
        for row in self.conn.execute(
                "SELECT video_id, stream_id, created_at, gone_since FROM tw_broadcasts WHERE channel_id = ?",
                (channel_id,)).fetchall():
            if row["video_id"] in listed_ids or (live_stream_id is not None and row["stream_id"] == live_stream_id):
                continue
            if row["gone_since"] is not None:
                if row["video_id"] in approved:
                    to_look_up.append(row["video_id"])  # back on Twitch after a read that went wrong?
                continue
            if whole or (oldest is not None and row["created_at"] >= oldest):
                self._gone([row["video_id"]], now)  # it would have been on the page
            elif row["video_id"] in approved:
                to_look_up.append(row["video_id"])  # pushed off the page: does Twitch still have it?
            else:
                # Pushed off the page and not approved: no longer offered.
                self.conn.execute("DELETE FROM tw_broadcasts WHERE video_id = ?", (row["video_id"],))
        known = {row[0] for row in self.conn.execute("SELECT video_id FROM tw_broadcasts WHERE channel_id = ?",
                                                     (channel_id,))}
        to_look_up += sorted(approved - known)
        self._look_up(channel_id, to_look_up, purpose, now)

        self.conn.execute(
            "INSERT INTO tw_broadcast_reads (channel_id, read_at) VALUES (?, ?) "
            "ON CONFLICT(channel_id) DO UPDATE SET read_at = excluded.read_at", (channel_id, now))
        return len(listed)

    def _look_up(self, channel_id: str, video_ids: list[str], purpose: str, now: str) -> None:
        """Get Videos by id: a broadcast Twitch still has is stored again;
        one it doesn't answer for is gone."""
        for chunk in _chunks(video_ids):
            answer = self.client.get("videos", [("id", v) for v in chunk], purpose=purpose)
            found = {row["video_id"]: row for row in (_broadcast(item, channel_id)
                                                     for item in answer.get("data") or []) if row is not None}
            for row in found.values():
                self._store(row, now)
            self._gone([v for v in chunk if v not in found], now)

    def _store(self, row: dict[str, Any], now: str) -> None:
        """Adds or updates one broadcast; a gone one that is listed again
        is back, and so is its approval. first_seen is kept."""
        self.conn.execute(
            "INSERT INTO tw_broadcasts (video_id, channel_id, stream_id, title, created_at, duration_s, "
            "thumbnail_url, description, first_seen) VALUES (:video_id, :channel_id, :stream_id, :title, "
            ":created_at, :duration_s, :thumbnail_url, :description, :now) ON CONFLICT(video_id) DO UPDATE SET "
            "stream_id = excluded.stream_id, title = excluded.title, created_at = excluded.created_at, "
            "duration_s = excluded.duration_s, thumbnail_url = excluded.thumbnail_url, "
            "description = excluded.description, gone_since = NULL "
            "WHERE tw_broadcasts.channel_id = excluded.channel_id",
            {**row, "now": now})
        self.conn.execute("UPDATE tw_broadcast_approvals SET missing_since = NULL WHERE video_id = ?",
                          (row["video_id"],))

    def _gone(self, video_ids: list[str], now: str) -> None:
        for video_id in video_ids:
            self.conn.execute("UPDATE tw_broadcasts SET gone_since = ? WHERE video_id = ? AND gone_since IS NULL",
                              (now, video_id))
            # Also for an approval with no broadcast row (a restored
            # backup's), which Twitch didn't answer for.
            self.conn.execute(
                "UPDATE tw_broadcast_approvals SET missing_since = ? WHERE video_id = ? AND missing_since IS NULL",
                (now, video_id))

    def prune(self) -> int:
        """Delete gone broadcasts and approvals GONE_DAYS after Twitch
        stopped answering for them. Hourly, from LivePoll.prune()."""
        cutoff = _iso(self.now() - timedelta(days=GONE_DAYS))
        deleted = self.conn.execute("DELETE FROM tw_broadcast_approvals WHERE missing_since < ?",
                                    (cutoff,)).rowcount
        deleted += self.conn.execute("DELETE FROM tw_broadcasts WHERE gone_since < ?", (cutoff,)).rowcount
        return deleted


# ---- what OptiGate saw of a broadcast's stream ----

def seen_in_streams(conn: sqlite3.Connection, stream_ids: Iterable[str]) -> dict[str, dict]:
    """Per stream: what OptiGate saw of it while it was live, from the
    categories the poll saw it in (kept 60 days, step 7), its flags
    (kept 30 days) and the Watch page's log. Each entry is
    {"categories": {id: name}, "labels": set}, the categories in the
    order they were first seen. For the parent's rows (design
    "Blocked-category warning"), the Report's (proxy.py) and the
    child's list (broadcast_kids.py)."""
    ids = sorted(set(stream_ids))
    found: dict[str, dict] = {}
    if not ids:
        return found

    def entry(stream_id: str) -> dict:
        return found.setdefault(stream_id, {"categories": {}, "labels": set()})
    marks = ",".join("?" * len(ids))
    blocked_names = BLOCKED.titles(conn, "category")
    for row in conn.execute(f"SELECT stream_id, category_id, category_name FROM tw_stream_categories "
                            f"WHERE stream_id IN ({marks}) ORDER BY first_seen_at, category_id", ids):
        entry(row["stream_id"])["categories"][row["category_id"]] = row["category_name"]
    for row in conn.execute(f"SELECT stream_id, labels, category_id, category_name FROM tw_stream_flags "
                            f"WHERE stream_id IN ({marks})", ids):
        item = entry(row["stream_id"])
        item["labels"] |= stored_labels(row["labels"])
        if row["category_id"]:
            item["categories"][row["category_id"]] = item["categories"].get(row["category_id"]) or \
                row["category_name"]
    for row in conn.execute(f"SELECT DISTINCT stream_id, category_id, category_name FROM tw_watch_events "
                            f"WHERE stream_id IN ({marks}) AND category_id IS NOT NULL", ids):
        categories = entry(row["stream_id"])["categories"]
        categories[row["category_id"]] = categories.get(row["category_id"]) or row["category_name"]
    for item in found.values():
        item["categories"] = {cid: name or blocked_names.get(cid) or cid for cid, name in item["categories"].items()}
    return found


def blocked_categories(conn: sqlite3.Connection, video_id: str) -> list[str]:
    """The names of the blocked categories the broadcast's stream showed
    while it was live, sorted: what its Report row names when it plays."""
    row = conn.execute("SELECT stream_id FROM tw_broadcasts WHERE video_id = ?", (video_id,)).fetchone()
    if row is None or not row["stream_id"]:
        return []
    seen = seen_in_streams(conn, [row["stream_id"]]).get(row["stream_id"])
    if seen is None:
        return []
    blocked = BLOCKED.ids(conn, "category")
    return sorted((name for cid, name in seen["categories"].items() if cid in blocked), key=str.lower)
