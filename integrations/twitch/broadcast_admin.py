"""Integrations > Twitch, past broadcasts (internal #332 step 2; design
the internal design notes, "What the parent sees" and
"Blocked-category warning"). The service behind the past-broadcast
routes in webapi.py; loaded by the dashboard only.

A parent approves past broadcasts one by one or in bulk, from one
channel's panel or from the list of every approved channel's broadcasts
waiting. An approval has no audience of its own: it follows the
channel's. What OptiGate already knows about a broadcast's stream (its
flags while live, the category a child watched it in) is shown with
it, and approving one whose stream showed a blocked category must be
confirmed; it plays anyway once approved. Several a child asked for
together are answered at once (step 8, "Asking for several at once").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db
import system_events
from services.admin import display_name as admin_name
from services import curated_requests
from services.result import Notice, ServiceError, chain, not_found
from services.timefmt import iso_utc

from og_integrations.twitch import helix
from og_integrations.twitch.admin import REQUESTS, _channel, _client, _helix_error
from og_integrations.twitch.broadcasts import BroadcastList, seen_in_streams
from og_integrations.twitch.config import BLOCKED
from og_integrations.twitch.wont_play import WontPlayMarks

# The ages the bulk view filters by; None is everything.
AGES = (7, 30)
# Broadcasts one approval or removal may name: every approved channel's
# newest page, with room to spare.
MAX_DECISION = 2000
_ID = re.compile(r"[0-9]{1,20}")
# The most past broadcasts a child may ask for together (design
# "Asking for several at once"), and the batch's id
# (broadcast_kids.ask_for_broadcasts).
MAX_BATCH = 10
_BATCH = re.compile(r"[0-9a-f]{16}")
# Twitch's thumbnail URLs carry the size to fill in.
_THUMB_WIDTH, _THUMB_HEIGHT = "320", "180"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _thumbnail(url: str | None) -> str | None:
    return url.replace("%{width}", _THUMB_WIDTH).replace("%{height}", _THUMB_HEIGHT) if url else None


def _rows(conn, where: str, params: tuple) -> list[dict]:
    blocked = BLOCKED.ids(conn, "category")
    rows = conn.execute(
        "SELECT b.*, EXISTS (SELECT 1 FROM tw_broadcast_wont_play w WHERE w.video_id = b.video_id) AS wont_play, "
        "c.display_name, c.login, a.approved_at, a.approved_by FROM tw_broadcasts b "
        "JOIN tw_channels c ON c.channel_id = b.channel_id "
        "LEFT JOIN tw_broadcast_approvals a ON a.video_id = b.video_id "
        f"WHERE b.gone_since IS NULL AND {where} ORDER BY b.created_at DESC, b.video_id DESC", params).fetchall()
    known = seen_in_streams(conn, {r["stream_id"] for r in rows if r["stream_id"]})
    out = []
    for r in rows:
        seen = known.get(r["stream_id"]) if r["stream_id"] else None
        categories = sorted(({"id": cid, "name": name, "blocked": cid in blocked}
                             for cid, name in (seen["categories"] if seen else {}).items()),
                            key=lambda c: c["name"].lower())
        out.append({
            "video_id": r["video_id"], "channel_id": r["channel_id"], "channel_title": r["display_name"],
            "title": r["title"], "description": r["description"], "created_at": iso_utc(r["created_at"]),
            "duration_s": r["duration_s"],
            "thumbnail_url": _thumbnail(r["thumbnail_url"]),
            # For the parent to watch it on twitch.tv first.
            "url": f"https://www.twitch.tv/videos/{r['video_id']}",
            "approved": r["approved_at"] is not None, "approved_at": iso_utc(r["approved_at"]),
            "approved_by": r["approved_by"],
            # It wouldn't start for someone (subscribers only);
            # approving it again clears this.
            "wont_play": bool(r["wont_play"]),
            # Nothing seen of its stream: no warning, but not "allowed"
            # either.
            "category_known": bool(categories),
            "categories": categories,
            "labels": sorted(seen["labels"]) if seen else [],
        })
    return out


def _read_at(conn, channel_ids: list[str]) -> str | None:
    """When the least recently read of these channels was read; None if
    one never was."""
    reads = dict(conn.execute("SELECT channel_id, read_at FROM tw_broadcast_reads").fetchall())
    if not channel_ids or any(c not in reads for c in channel_ids):
        return None
    return iso_utc(min(reads[c] for c in channel_ids))


def by_id(conn, video_ids: list[str]) -> dict[str, dict]:
    """These broadcasts' rows by id, for the request list; one Twitch no
    longer has is left out."""
    ids = sorted(set(video_ids))
    if not ids:
        return {}
    return {r["video_id"]: r for r in _rows(conn, f"b.video_id IN ({','.join('?' * len(ids))})", tuple(ids))}


def channel_broadcasts(conn, channel_id: str) -> dict:
    """One approved channel's past broadcasts, approved or not."""
    _channel(conn, channel_id)
    return {"broadcasts": _rows(conn, "b.channel_id = ?", (channel_id,)),
            "read_at": _read_at(conn, [channel_id])}


def waiting(conn, *, channel_id: str | None = None, days: int | None = None) -> dict:
    """Every approved channel's past broadcasts not approved yet, newest
    first, optionally one channel's and only the last `days` days'."""
    if days is not None and days not in AGES:
        raise ServiceError("twitch.broadcasts.bad_age", "Choose last 7 days, last 30 days or everything.",
                           field="days")
    where, params = ["a.video_id IS NULL"], []
    if channel_id:
        where.append("b.channel_id = ?")
        params.append(channel_id)
    if days is not None:
        where.append("b.created_at >= ?")
        params.append((_now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    channels = [dict(r) for r in conn.execute(
        "SELECT channel_id, display_name FROM tw_channels ORDER BY display_name COLLATE NOCASE")]
    return {"broadcasts": _rows(conn, " AND ".join(where), tuple(params)),
            "channels": channels,
            "read_at": _read_at(conn, [c["channel_id"] for c in channels])}


def refresh(conn, channel_id: str | None = None) -> Notice:
    """Ask Twitch now for one channel's newest past broadcasts (its panel
    opening) or every approved channel's ("Refresh now")."""
    if channel_id is not None:
        _channel(conn, channel_id)
        channel_ids = [channel_id]
    else:
        channel_ids = [row[0] for row in conn.execute("SELECT channel_id FROM tw_channels ORDER BY channel_id")]
    try:
        BroadcastList(conn, _client(conn), _now).refresh(channel_ids, purpose="approval")
    except helix.HelixError as exc:
        raise _helix_error(exc) from None
    return Notice("twitch.broadcasts.refreshed", "Asked Twitch for the newest past broadcasts.")


def _video_ids(video_ids: list[str]) -> list[str]:
    if not video_ids or len(video_ids) > MAX_DECISION or not all(_ID.fullmatch(v) for v in video_ids):
        raise ServiceError("twitch.broadcasts.bad_selection", "Tick at least one past broadcast.",
                           field="video_ids")
    return sorted(set(video_ids))


@dataclass(frozen=True)
class Answering:
    """The child's requests a parent answered with an approval: these
    approved, and (asked for in the same batch) these declined, each
    with the note."""
    approved: tuple[int, ...]
    note: str
    declined: tuple[int, ...] = ()


def approve(conn, video_ids: list[str], *, confirm_blocked: bool = False,
            answering: Answering | None = None) -> Notice:
    """Approve these past broadcasts for whoever has their channel. One
    whose stream showed a blocked category is approved only once the
    parent has confirmed it; any that are no longer offered are skipped.
    `answering` is set when a parent approved from a child's request:
    its answers and note are saved with the approval."""
    ids = _video_ids(video_ids)
    marks = ",".join("?" * len(ids))
    rows = _rows(conn, f"b.video_id IN ({marks})", tuple(ids))
    if not rows:
        raise not_found("twitch.broadcasts.gone", "Those past broadcasts are no longer offered.")
    flagged = [r for r in rows if any(c["blocked"] for c in r["categories"])]
    if flagged and not confirm_blocked:
        raise ServiceError(
            "twitch.broadcasts.confirm_blocked",
            "{count} of these showed a blocked category: {titles}. Approve them anyway?",
            params={"count": len(flagged), "titles": ", ".join(r["title"] for r in flagged)}, status=409)
    now, admin = db.now_iso(), admin_name(conn)
    with db.transaction(conn):
        conn.executemany(
            "INSERT OR IGNORE INTO tw_broadcast_approvals (video_id, channel_id, approved_at, approved_by) "
            "VALUES (?, ?, ?, ?)", [(r["video_id"], r["channel_id"], now, admin) for r in rows])
        # Approving again clears "wouldn't play" (a slow start or a false
        # report mustn't hide a broadcast for good).
        WontPlayMarks(conn).clear(ids)
        # A child who asked for one sees "A parent said yes."
        approved = [r["video_id"] for r in rows]
        conn.execute(
            f"UPDATE tw_requests SET status = 'approved', decided_at = ? WHERE status = 'pending' "
            f"AND kind = 'broadcast' AND target_id IN ({','.join('?' * len(approved))})", (now, *approved))
        if answering is not None:
            for request_id in answering.approved:
                curated_requests.answer(conn, REQUESTS, request_id, "approved", answering.note)
            for request_id in answering.declined:
                curated_requests.answer(conn, REQUESTS, request_id, "declined", answering.note)
        channels = ", ".join(sorted({r["channel_title"] for r in rows}, key=str.lower))
        blocked = ", ".join(sorted({c["name"] for r in flagged for c in r["categories"] if c["blocked"]},
                                   key=str.lower))
        system_events.log_event(
            conn, "integrations", "info",
            f"{len(rows)} Twitch past broadcast(s) of {channels} approved by {admin}"
            + (f", {len(flagged)} despite the blocked category {blocked}." if flagged else "."))
    notice = Notice("twitch.broadcasts.approved", "Approved {count} past broadcast(s).", {"count": len(rows)})
    skipped = len(ids) - len(rows)
    if skipped:
        return chain(notice, [Notice("twitch.broadcasts.skipped", " {count} were no longer offered.",
                                     {"count": skipped})])
    return notice


def decide_batch(conn, batch_id: str, video_ids: list[str], *, note: str = "",
                 confirm_blocked: bool = False) -> Notice:
    """A parent's answer to past broadcasts a child asked for together:
    the ticked ones (`video_ids`) approved as approve() does, the rest
    declined, in one transaction; none ticked declines them all. One
    note goes with each answer. One Twitch no longer has can only be
    declined."""
    rows = conn.execute("SELECT id, target_id, title, status FROM tw_requests WHERE batch_id = ? ORDER BY id",
                        (batch_id,)).fetchall() if _BATCH.fullmatch(batch_id) else []
    if not rows:
        raise REQUESTS.not_found()
    waiting = {r["target_id"]: r for r in rows if r["status"] == "pending"}
    if not waiting:
        raise REQUESTS.already_decided()
    ticked = set(video_ids)
    if not ticked <= waiting.keys():
        raise ServiceError("twitch.request.batch_not_asked",
                           "Only past broadcasts still waiting in this request can be approved.", field="video_ids")
    declined = tuple(r["id"] for v, r in waiting.items() if v not in ticked)
    if not ticked:
        with db.transaction(conn):
            for request_id in declined:
                curated_requests.answer(conn, REQUESTS, request_id, "declined", note)
        return Notice("twitch.request.batch_declined", "Declined {count} past broadcast(s).",
                      {"count": len(declined)})
    offered = by_id(conn, list(ticked))
    gone = [waiting[v]["title"] for v in sorted(ticked) if v not in offered]
    if gone:
        raise ServiceError("twitch.request.batch_gone",
                           "No longer on Twitch, so it can only be declined: {titles}.",
                           params={"titles": ", ".join(gone)}, status=409)
    notice = approve(conn, sorted(ticked), confirm_blocked=confirm_blocked,
                     answering=Answering(tuple(waiting[v]["id"] for v in sorted(ticked)), note, declined))
    if declined:
        return chain(notice, [Notice("twitch.request.batch_rest_declined", " Declined the other {count}.",
                                     {"count": len(declined)})])
    return notice


def remove_approval(conn, video_ids: list[str]) -> Notice:
    """Take these approvals away; the broadcasts stop playing at once."""
    ids = _video_ids(video_ids)
    marks = ",".join("?" * len(ids))
    with db.transaction(conn):
        removed = conn.execute(f"DELETE FROM tw_broadcast_approvals WHERE video_id IN ({marks})", tuple(ids)).rowcount
        if removed:
            system_events.log_event(conn, "integrations", "info",
                                    f"Approval of {removed} Twitch past broadcast(s) removed by {admin_name(conn)}.")
    return Notice("twitch.broadcasts.unapproved", "Removed the approval of {count} past broadcast(s).",
                  {"count": removed})
