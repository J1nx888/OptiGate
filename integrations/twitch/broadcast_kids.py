"""Past broadcasts on the Watch page, the kid's side (internal #332 step 4;
design "What the child sees", "Inside the player", "Subscriber-only
broadcasts"). The service behind watch.py's broadcast routes; loaded by
the dashboard only.

An approved channel's past broadcasts, newest first, approved or not
(owner decision: a child sees the ones waiting and can ask); asking a
parent for one (step 5), or for several as one request (step 8); one
broadcast's decision, which the page asks
for at every poll while it plays; and the page's report that one never
started, which hides it from this child until a parent approves it again.

Every answer comes from decision.StreamPolicy.decide_broadcast(), the
check the proxy runs on the player's embed request. A channel that
isn't approved for the viewer is a 404, with nothing about it, as in
kids.py.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3

import db
import system_events
from services import curated_requests, watch_viewer
from services.result import Notice, ServiceError

from og_integrations.twitch import broadcast_admin, decision, kids
from og_integrations.twitch.admin import REQUESTS
from og_integrations.twitch.broadcast_admin import _thumbnail
from og_integrations.twitch.broadcasts import seen_in_streams
from og_integrations.twitch.decision import BroadcastDecision, StreamPolicy
from og_integrations.twitch.wont_play import WontPlayMarks

_ID = re.compile(r"[0-9]{1,20}")
_COLUMNS = ("b.video_id, b.channel_id, b.stream_id, b.title, b.description, b.created_at, b.duration_s, "
            "b.thumbnail_url, b.gone_since, a.video_id IS NOT NULL AS approved")
_FROM = "tw_broadcasts b LEFT JOIN tw_broadcast_approvals a ON a.video_id = b.video_id"


def _approved_channel(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, channel_id: str) -> None:
    if not _ID.fullmatch(channel_id) or not decision.SCOPE.approved_for(conn, "channel", channel_id, viewer.device):
        raise ServiceError("twitch.watch.not_approved", "That channel isn't on your list.", status=404)


def _played(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> dict[str, list[str]]:
    """Per stream id: the names of the categories it was seen in, in the
    order played (design "Categories played")."""
    seen = seen_in_streams(conn, {r["stream_id"] for r in rows if r["stream_id"]})
    return {stream_id: list(item["categories"].values()) for stream_id, item in seen.items()}


def _entry(row: sqlite3.Row, found: BroadcastDecision, statuses: dict[str, str],
           played: dict[str, list[str]]) -> dict:
    return {
        "video_id": row["video_id"],
        "channel_id": row["channel_id"],
        "title": row["title"],
        "description": row["description"],
        # What its stream played, as far as OptiGate saw; [] when unknown.
        "categories": played.get(row["stream_id"], []) if row["stream_id"] else [],
        "created_at": row["created_at"],
        "duration_s": row["duration_s"],
        "thumbnail_url": _thumbnail(row["thumbnail_url"]),
        "approved": bool(row["approved"]),
        "playable": found.allowed,
        "reason": None if found.allowed else found.reason,
        # Only one a parent hasn't approved can be asked for; a channel a
        # parent blocked can't (as kids.py's streams).
        "can_ask": found.reason == decision.BROADCAST_NOT_APPROVED,
        # The viewer's latest request for it, if any.
        "asked": statuses.get(row["video_id"]),
    }


def broadcasts(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, channel_id: str) -> dict:
    """The channel's past broadcasts for the viewer, newest first. Left
    out: one Twitch no longer has, and one that wouldn't play for them
    (until a parent approves it again)."""
    _approved_channel(conn, viewer, channel_id)
    policy = StreamPolicy(conn)
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM {_FROM} WHERE b.channel_id = ? AND b.gone_since IS NULL "
        "ORDER BY b.created_at DESC, b.video_id DESC", (channel_id,)).fetchall()
    hidden = WontPlayMarks(conn).of(viewer.requester)
    rows = [row for row in rows if row["video_id"] not in hidden]
    statuses = kids.asked(conn, viewer, "broadcast")
    found = policy.decide_broadcasts(viewer.device, channel_id, rows)
    played = _played(conn, rows)
    return {"broadcasts": [_entry(row, decided, statuses, played) for row, decided in zip(rows, found)]}


def _row(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, video_id: str) -> sqlite3.Row:
    row = conn.execute(f"SELECT {_COLUMNS} FROM {_FROM} WHERE b.video_id = ?",
                       (video_id,)).fetchone() if _ID.fullmatch(video_id) else None
    if row is None or not decision.SCOPE.approved_for(conn, "channel", row["channel_id"], viewer.device):
        raise ServiceError("twitch.watch.broadcast_unknown", "That past broadcast isn't on your list.", status=404)
    return row


def broadcast(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, video_id: str) -> dict:
    """One past broadcast's decision for the viewer: what the page checks
    at every poll while it plays."""
    row = _row(conn, viewer, video_id)
    return _entry(row, StreamPolicy(conn).decide_broadcast(viewer.device, video_id),
                  kids.asked(conn, viewer, "broadcast"), _played(conn, [row]))


def ask_for_broadcast(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, video_id: str) -> Notice:
    """A request to watch one past broadcast a parent hasn't approved. What
    the parent sees is copied from OptiGate's own rows, never from the
    request, with what OptiGate saw in its stream while it was live."""
    found = broadcast(conn, viewer, video_id)
    if found["playable"]:
        raise ServiceError("watch.request.already_approved", "You can already watch that.", status=409)
    if found["reason"] == decision.BLOCKED_BY_PARENT:
        raise ServiceError("watch.request.blocked", "A parent has blocked that, so it can't be asked for.",
                           status=403)
    if not found["can_ask"]:
        raise ServiceError("twitch.watch.cannot_ask_broadcast", "There's nothing to ask for on this broadcast.",
                           status=409)
    return _create(conn, viewer, found)


def _create(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, found: dict,
            batch_id: str | None = None) -> Notice:
    """The request row for one askable broadcast (`found`, its _entry)."""
    video_id = found["video_id"]
    row = broadcast_admin.by_id(conn, [video_id]).get(video_id)
    channel = conn.execute("SELECT login FROM tw_channels WHERE channel_id = ?", (found["channel_id"],)).fetchone()
    if row is None or channel is None:
        raise ServiceError("twitch.watch.broadcast_unknown", "That past broadcast isn't on your list.", status=404)
    category = next((c for c in row["categories"] if c["blocked"]), None) or next(iter(row["categories"]), None)
    target = {
        "title": row["title"],
        "channel_id": row["channel_id"],
        "channel_title": row["channel_title"],
        "thumbnail_url": row["thumbnail_url"],
        "login": channel["login"],
        "labels": json.dumps(row["labels"]),
        "category_id": category["id"] if category else None,
        "category_name": category["name"] if category else None,
    }
    return curated_requests.create(conn, REQUESTS, viewer, "broadcast", video_id,
                                   lookup=lambda _conn, _kind, _target: target,
                                   refuse=lambda *_args: None, extra={"batch_id": batch_id})


def ask_for_broadcasts(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, video_ids: list[str]) -> Notice:
    """Several past broadcasts of one channel asked for as one request
    (design "Asking for several at once"): a row each, sharing a
    batch_id, so each is capped, answered and shown to the child as a
    single ask is, and the parent answers them on one card. Ones that
    can't be asked for any more (approved, or already asked for
    meanwhile) are left out; the rest are recorded all or nothing."""
    ids = list(dict.fromkeys(video_ids))
    if not ids or len(ids) > broadcast_admin.MAX_BATCH:
        raise ServiceError("twitch.watch.batch_size", "Tick between 1 and {max} past broadcasts.",
                           params={"max": broadcast_admin.MAX_BATCH}, field="video_ids")
    found = [broadcast(conn, viewer, video_id) for video_id in ids]
    if len({entry["channel_id"] for entry in found}) > 1:
        raise ServiceError("twitch.watch.batch_channels", "Ask for one channel's past broadcasts at a time.",
                           field="video_ids")
    askable = [entry for entry in found if entry["can_ask"] and entry["asked"] != "pending"]
    if not askable:
        raise ServiceError("twitch.watch.cannot_ask_broadcast", "There's nothing to ask for on this broadcast.",
                           status=409)
    if len(askable) == 1:
        return _create(conn, viewer, askable[0])
    batch_id = secrets.token_hex(8)
    with db.transaction(conn):
        for entry in askable:
            _create(conn, viewer, entry, batch_id)
    return Notice("twitch.watch.asked_several", "Asked a parent for {count} past broadcasts.",
                  {"count": len(askable)})


def report_wont_play(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, video_id: str) -> None:
    """The page's player didn't start this broadcast in time: most likely
    it is for subscribers only, which Twitch's API can't tell (C13). It
    is hidden from this child's list and marked on the parent's rows;
    approving it again clears the mark, so a slow connection can't hide
    it for good. Only a broadcast the viewer may play can be reported."""
    row = _row(conn, viewer, video_id)
    if not StreamPolicy(conn).decide_broadcast(viewer.device, video_id).allowed:
        raise ServiceError("twitch.watch.broadcast_refused", "That past broadcast can't play.", status=409)

    marks = WontPlayMarks(conn)
    if video_id in marks.of(viewer.requester):
        return

    with db.transaction(conn):
        marks.add(viewer.requester, video_id)
        name = conn.execute("SELECT display_name FROM tw_channels WHERE channel_id = ?",
                            (row["channel_id"],)).fetchone()
        system_events.log_event(
            conn, "integrations", "info",
            f"A Twitch past broadcast of {name['display_name'] if name else row['channel_id']} wouldn't play "
            f"on the Watch page for {viewer.name}, so it left their list",
            f"video {video_id}, \"{row['title']}\", on device {viewer.device['id']}. It may be for subscribers "
            "only. Approving it again shows it again.")
