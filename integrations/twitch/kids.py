"""The Watch page's Twitch section, the kid's side (internal #152 step B8;
design "The Watch page", "Channel changes inside the player"). The
service behind watch.py; loaded by the dashboard only.

The person's approved channels with what each is streaming and whether
it may play; one channel's decision, which the page asks for at every
poll and removes the player on a deny; asking a parent for one stream a
label or a blocked category refused; and the watch log, including a
player that showed another channel (or, for a past broadcast, another
video) than the one it was made for.

Every answer comes from decision.StreamPolicy, the same check the proxy
runs on the player's embed request. The page never learns anything
about a channel that isn't approved for the viewer. Kid-facing: the
viewer is identified by source IP only (watch_viewer).
"""
from __future__ import annotations

import json
import re
import sqlite3

import db
import device_identity
import integration_registry as registry
import logging_util
from integration_categories import CategoryScope
from services import curated_requests, watch_viewer
from services.result import Notice, ServiceError
from site_policy import SitePolicy

from og_integrations.twitch import decision
from og_integrations.twitch.admin import REQUESTS
from og_integrations.twitch.config import TwitchConfig
from og_integrations.twitch.decision import StreamDecision, StreamPolicy
from og_integrations.twitch.labels import stored_labels
from og_integrations.twitch.live import KEY, LiveState

EVENTS = ("play", "pause", "end", "progress", "unapproved")
_CHANNEL_ID = re.compile(r"[0-9]{1,20}")
_LOGIN = re.compile(r"[a-z0-9_]{1,25}")
# What a kid may ask a parent to lift for one stream.
_ASKABLE = (decision.CATEGORY_BLOCKED, decision.LABEL_REFUSED)
UNAPPROVED_PLAY = "tw_unapproved_play"


def _block_reason(conn: sqlite3.Connection, device: sqlite3.Row) -> tuple[str, str] | None:
    entry = registry.get(KEY)
    found = SitePolicy(conn).first_block(device, entry.embed.blocking_hosts, scope=CategoryScope(conn, entry))
    return None if found is None else (found.kind, found.name)


watch_viewer.register(watch_viewer.WatchSection(
    key=KEY,
    switched_on=decision.managed,
    block_reason=_block_reason,
    not_on=("twitch.watch.not_on", "Twitch on this page isn't turned on for {name}."),
    blocked=("twitch.watch.blocked_now", "Twitch isn't available right now."),
    request_table=REQUESTS.table,
))


def require(conn: sqlite3.Connection, viewer: watch_viewer.Viewer | None) -> watch_viewer.Viewer:
    """The viewer, or the section's first refusal (watch_viewer)."""
    found = watch_viewer.access(conn, viewer, KEY) if viewer is not None else None
    return watch_viewer.require_curated(viewer, found)


# ---- channels ----

def asked(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, kind: str = "stream") -> dict[str, str]:
    """The status of the viewer's latest request for each stream (or
    channel, by `kind`)."""
    user_id, device_id = viewer.requester
    column, value = ("user_id", user_id) if user_id is not None else ("device_id", device_id)
    rows = conn.execute(
        f"SELECT target_id, status FROM tw_requests WHERE {column} = ? AND kind = ? ORDER BY id", (value, kind))
    return {row["target_id"]: row["status"] for row in rows}


def _entry(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, row: sqlite3.Row, found: StreamDecision,
           statuses: dict[str, str]) -> dict:
    state = found.state
    if found.reason in (decision.NOT_MANAGED, decision.NOT_APPROVED):
        state = None
    elif state is None and found.reason != decision.STATE_UNKNOWN:
        # Refused before the live state was read (blocked by a parent):
        # still say whether it is on.
        state = LiveState.read(conn, row["channel_id"])
    live = state is not None and state.live and bool(state.stream_id)
    labels = found.labels
    if found.reason == decision.CATEGORY_BLOCKED and state is not None:
        labels = StreamPolicy(conn).unlifted_labels(viewer.device, row["channel_id"], state)
    names = decision.label_names(conn, labels)
    return {
        "channel_id": row["channel_id"],
        "login": row["login"],
        "display_name": row["display_name"],
        "picture_url": row["picture_url"],
        # None: OptiGate doesn't know right now (decision check 5).
        "live": None if state is None else live,
        "title": state.title if live else None,
        "category_name": state.category_name if live else None,
        "no_category": live and state.category_id is None,
        "playable": found.allowed,
        "reason": None if found.allowed else found.reason,
        "labels": [names[label] for label in labels],
        "category": (found.category[1] or found.category[0]) if found.category else None,
        "can_ask": found.reason in _ASKABLE and live,
        "asked": statuses.get(state.stream_id) if live else None,
    }


def channels(conn: sqlite3.Connection, viewer: watch_viewer.Viewer) -> dict:
    """The viewer's approved channels: playable streams first, then the
    other live ones, then the rest, each by name. `poll_seconds` is how
    often the page asks again (the live poll's own interval)."""
    ids = decision.SCOPE.approved_ids(conn, "channel", viewer.device)
    policy = StreamPolicy(conn)
    statuses = asked(conn, viewer)
    entries = []
    for row in conn.execute("SELECT channel_id, login, display_name, picture_url FROM tw_channels"):
        if row["channel_id"] in ids:
            entries.append(_entry(conn, viewer, row, policy.decide(viewer.device, row["channel_id"]), statuses))
    entries.sort(key=lambda e: (not e["playable"], not e["live"], e["display_name"].lower()))
    return {"channels": entries, "poll_seconds": TwitchConfig(conn).poll_seconds()}


def channel(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, channel_id: str) -> dict:
    """One channel's decision for the viewer: what the page checks at
    every poll while it plays. A channel that isn't approved for the
    viewer is a 404, with nothing about it."""
    row = conn.execute("SELECT channel_id, login, display_name, picture_url FROM tw_channels WHERE channel_id = ?",
                       (channel_id,)).fetchone() if _CHANNEL_ID.fullmatch(channel_id) else None
    if row is None or not decision.SCOPE.approved_for(conn, "channel", channel_id, viewer.device):
        raise ServiceError("twitch.watch.not_approved", "That channel isn't on your list.", status=404)
    return _entry(conn, viewer, row, StreamPolicy(conn).decide(viewer.device, channel_id), asked(conn, viewer))


# ---- asking for one stream ----

def ask_for_stream(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, channel_id: str) -> Notice:
    """A request to watch the stream the channel is on now, despite the
    labels or the blocked category that refused it. What the parent sees
    is copied from OptiGate's own state, never from the request."""
    found = channel(conn, viewer, channel_id)
    if found["playable"]:
        raise ServiceError("watch.request.already_approved", "You can already watch that.", status=409)
    if found["reason"] == decision.BLOCKED_BY_PARENT:
        raise ServiceError("watch.request.blocked", "A parent has blocked that, so it can't be asked for.",
                           status=403)
    state = LiveState.read(conn, channel_id)
    if not found["can_ask"] or state is None or not state.stream_id:
        raise ServiceError("twitch.watch.cannot_ask", "There's nothing to ask for on this channel right now.",
                           status=409)
    policy = StreamPolicy(conn)
    refused = policy.decide(viewer.device, channel_id)
    labels = refused.labels or policy.unlifted_labels(viewer.device, channel_id, state)
    target = {
        "title": state.title or found["display_name"],
        "channel_id": channel_id,
        "channel_title": found["display_name"],
        "thumbnail_url": found["picture_url"],
        "login": found["login"],
        "labels": json.dumps(list(labels)),
        "category_id": refused.category[0] if refused.category else None,
        "category_name": refused.category[1] if refused.category else None,
    }
    return curated_requests.create(conn, REQUESTS, viewer, "stream", state.stream_id,
                                   lookup=lambda _conn, _kind, _target: target,
                                   refuse=lambda *_args: None)


def list_requests(conn: sqlite3.Connection, viewer: watch_viewer.Viewer) -> list[dict]:
    out = []
    for r in curated_requests.own_list(conn, REQUESTS, viewer):
        labels = sorted(stored_labels(r["labels"]))
        names = decision.label_names(conn, labels)
        out.append({
            "id": r["id"], "kind": r["kind"], "target_id": r["target_id"], "title": r["title"],
            "channel_id": r["channel_id"], "channel_title": r["channel_title"],
            "thumbnail_url": r["thumbnail_url"], "labels": [names[label] for label in labels],
            "category_name": r["category_name"], "status": r["status"], "parent_note": r["parent_note"],
            "created_at": r["created_at"], "decided_at": r["decided_at"],
        })
    return out


def cancel_request(conn, viewer: watch_viewer.Viewer, request_id: int) -> Notice:
    return curated_requests.cancel(conn, REQUESTS, viewer, request_id)


def dismiss_request(conn, viewer: watch_viewer.Viewer, request_id: int) -> Notice:
    return curated_requests.dismiss(conn, REQUESTS, viewer, request_id)


def dismiss_answered(conn, viewer: watch_viewer.Viewer) -> Notice:
    return curated_requests.dismiss_answered(conn, REQUESTS, viewer)


# ---- what played ----

def record_event(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, channel_id: str, event: str,
                 position: float | None, shown: str | None, *, ip: str | None = None,
                 video_id: str | None = None) -> None:
    """One player event for an approved channel, with the stream and
    category the live poll last saw, or for one of its past broadcasts
    (`video_id`, internal #332), with neither. 'unapproved' is the page's
    self-check finding the player on another channel or broadcast
    (`shown`, its login name or video id) or saying none: it is also put
    in access_log for the Report."""
    if event not in EVENTS:
        raise ServiceError("watch.event.bad", "Unknown player event.", field="event")
    if not _CHANNEL_ID.fullmatch(channel_id) or not decision.SCOPE.approved_for(
            conn, "channel", channel_id, viewer.device):
        raise ServiceError("watch.event.bad", "Unknown player event.", field="channel_id")
    if video_id is not None and (not _CHANNEL_ID.fullmatch(video_id) or conn.execute(
            "SELECT 1 FROM tw_broadcasts WHERE video_id = ? AND channel_id = ?",
            (video_id, channel_id)).fetchone() is None):
        raise ServiceError("watch.event.bad", "Unknown player event.", field="video_id")
    if shown is not None and not (_CHANNEL_ID if video_id else _LOGIN).fullmatch(shown):
        raise ServiceError("watch.event.bad", "Unknown player event.", field="shown")
    if position is not None and not 0 <= position <= 7 * 24 * 60 * 60:
        position = None
    state = None if video_id else LiveState.read(conn, channel_id)
    live = state is not None and state.live
    user_id = viewer.user["id"] if viewer.user is not None else None
    conn.execute(
        "INSERT INTO tw_watch_events (ts, device_id, user_id, channel_id, event, position_seconds, stream_id, "
        "category_id, category_name, video_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (db.now_iso(), viewer.device["id"], user_id, channel_id, event, position, state.stream_id if live else None,
         state.category_id if live else None, state.category_name if live else None, video_id))
    if event == "unapproved":
        log_user_id, username, log_device_id = device_identity.log_identity_fields(viewer.device, viewer.user)
        logging_util.log_access(
            conn, user_id=log_user_id, username=username, domain=registry.get(KEY).embed.host,
            path=f"/?video={shown or ''}" if video_id else f"/?channel={shown or ''}", allowed=True,
            reason=UNAPPROVED_PLAY, device_id=log_device_id, ip_address=ip, series_id=shown or video_id or channel_id,
        )
