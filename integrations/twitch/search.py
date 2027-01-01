"""Kid search for Twitch channels (internal #152 step B9; design "Search").
The service behind watch.py's /search routes; loaded by the dashboard
only.

Twitch's channel search has no safe setting, so a result shows the
channel's name and picture (and "no category set" for a channel
streaming without one), and behind "More about this channel" its About
text and offline banner (owner decision 2026-10-24): no stream title,
preview or viewer count. Left out: channels on the block list, and
channels live right now with a label the person is refused or in a
blocked category. The labels come from one extra call for the whole
page; if it fails, nothing is shown. The About text and banner come from
another; if it fails, the results are shown without them.

Off per person until a parent switches it on (tw_people), with a daily
cap a parent sets ("No cap" included) plus "More today". The cap counts
each search once a day: today's searches are listed under the box (as
YouTube's are), and running one again costs nothing. Unlike YouTube it
asks Twitch again rather than showing a saved copy, so who is live and
with which labels is never out of date. Twitch has no
daily quota to protect, so the cap is guidance; the household-wide
PER_MINUTE guard and RESERVE keep searching from starving the live poll.

Every search is logged (tw_searches, and access_log as `tw_search` for
the Report). A channel request copies the channel's name and picture
from what search showed (tw_search_items), never from the request.
"""
from __future__ import annotations

import re
import sqlite3
import time
from urllib.parse import quote

import db
import device_identity
import logging_util
from services import curated_requests, watch_viewer
from services.result import Notice, ServiceError

from og_integrations.twitch import helix, kids, pictures
from og_integrations.twitch.admin import DEFAULT_SEARCH_CAP, REQUESTS, today
from og_integrations.twitch.config import BLOCKED
from og_integrations.twitch.decision import SCOPE, StreamPolicy
from og_integrations.twitch.live import label_ids

RESULTS = 20
MAX_QUERY_LEN = 100
# Household-wide searches a minute, whatever anyone's cap: each costs
# three of Twitch's points, well under its per-minute bucket (800 for an
# app).
PER_MINUTE = 20
# Points of Twitch's bucket left for the live poll: below this, searching
# waits until the bucket refills.
RESERVE = 100
ITEM_DAYS = 30
# Today's searches listed under the box, newest first.
TODAY_SHOWN = 10
SEARCH = "tw_search"
SEARCH_HOST = "www.twitch.tv"
_CHANNEL_ID = re.compile(r"[0-9]{1,20}")
_LOGIN = re.compile(r"[a-z0-9_]{1,25}")
# Twitch caps a channel's About text at 300 characters.
ABOUT_LEN = 300


def _person(viewer: watch_viewer.Viewer) -> int:
    # The section is only on for a person (decision.managed).
    return viewer.user["id"]


def state(conn: sqlite3.Connection, viewer: watch_viewer.Viewer) -> dict:
    """What the search box can do now. `cap` None is "No cap", and then
    `remaining_today` is None too. `reason`: 'disabled' or 'daily_limit'."""
    user_id = _person(viewer)
    row = conn.execute("SELECT search_enabled, search_cap, search_bonus, search_bonus_day FROM tw_people "
                       "WHERE user_id = ?", (user_id,)).fetchone()
    day, start = today(conn)
    enabled = row is not None and bool(row["search_enabled"])
    cap = row["search_cap"] if row is not None else DEFAULT_SEARCH_CAP
    bonus = max(0, row["search_bonus"] or 0) if row is not None and row["search_bonus_day"] == day else 0
    searched = todays_searches(conn, user_id, start)
    used = len(searched)
    remaining = None if cap is None else max(0, cap + bonus - used)
    reason = "disabled" if not enabled else "daily_limit" if remaining == 0 else None
    return {"enabled": enabled, "cap": cap, "bonus_today": bonus, "used_today": used,
            "remaining_today": remaining, "reason": reason,
            "today": searched[:TODAY_SHOWN] if enabled else []}


def todays_searches(conn: sqlite3.Connection, user_id: int, start: str) -> list[str]:
    """What this person searched for since the household's midnight,
    newest first, each once whatever its letter case: the searches the
    cap counts."""
    seen: dict[str, str] = {}
    for row in conn.execute("SELECT query FROM tw_searches WHERE user_id = ? AND ts >= ? ORDER BY id DESC",
                            (user_id, start)):
        seen.setdefault(row["query"].lower(), row["query"])
    return list(seen.values())


def _busy(conn: sqlite3.Connection) -> bool:
    recent = conn.execute("SELECT COUNT(*) FROM tw_searches WHERE ts >= ?",
                          (db.iso_secs_ago(60),)).fetchone()[0]
    if recent >= PER_MINUTE:
        return True
    bucket = helix.RateLimit.load(conn)
    return bucket is not None and bucket.remaining < RESERVE and time.time() < bucket.reset


def search(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, raw_query: str, *,
           ip: str | None = None) -> dict:
    found = state(conn, viewer)
    if not found["enabled"]:
        raise ServiceError("twitch.search.disabled", "Twitch search isn't turned on for you.", status=403)
    query = " ".join((raw_query or "").split())[:MAX_QUERY_LEN]
    if not query:
        raise ServiceError("watch.search.empty", "Type something to search for.", field="q")
    again = query.lower() in {q.lower() for q in todays_searches(conn, _person(viewer), today(conn)[1])}
    if found["reason"] == "daily_limit" and not again:
        raise ServiceError("twitch.search.daily_limit",
                           "You've used today's Twitch searches. A parent can give you more.", status=429)
    if _busy(conn):
        raise ServiceError("twitch.search.busy", "Lots of searching right now. Try again in a minute.",
                           status=429)

    user_id, device_id = _person(viewer), viewer.device["id"]
    client = helix.HelixClient(conn)
    try:
        answer = client.get("search/channels", {"query": query, "first": RESULTS}, purpose="search",
                            user_id=user_id, device_id=device_id)
        items = [item for item in answer.get("data") or []
                 if isinstance(item, dict) and _CHANNEL_ID.fullmatch(str(item.get("id") or ""))
                 and _LOGIN.fullmatch(str(item.get("broadcaster_login") or ""))][:RESULTS]
        info: dict[str, dict] = {}
        if items:
            # The labels and category of every channel on the page, in one
            # call: without them nothing is shown.
            channels = client.get("channels", [("broadcaster_id", item["id"]) for item in items],
                                  purpose="search", user_id=user_id, device_id=device_id)
            info = {c["broadcaster_id"]: c for c in channels.get("data") or []
                    if isinstance(c, dict) and isinstance(c.get("broadcaster_id"), str)}
    except helix.HelixError:
        raise ServiceError("twitch.search.unreachable", "Couldn't search Twitch just now. Try again in a minute.",
                           status=503) from None

    results = _filter(conn, viewer, items, info)
    _add_about(client, results, user_id, device_id)
    now = db.now_iso()
    with db.transaction(conn):
        for item in results:
            conn.execute(
                "INSERT INTO tw_search_items (channel_id, login, display_name, picture_url, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(channel_id) DO UPDATE SET login = excluded.login, "
                "display_name = excluded.display_name, picture_url = excluded.picture_url, "
                "last_seen_at = excluded.last_seen_at",
                (item["channel_id"], item["login"], item["display_name"], item["picture_url"], now))
        conn.execute("DELETE FROM tw_search_items WHERE last_seen_at < ?", (db.iso_secs_ago(ITEM_DAYS * 86400),))
        conn.execute("INSERT INTO tw_searches (ts, user_id, device_id, query, result_count) VALUES (?, ?, ?, ?, ?)",
                     (now, user_id, device_id, query, len(results)))
    log_user_id, username, log_device_id = device_identity.log_identity_fields(viewer.device, viewer.user)
    logging_util.log_access(
        conn, user_id=log_user_id, username=username, domain=SEARCH_HOST, path="/search?term=" + quote(query),
        allowed=True, reason=SEARCH, device_id=log_device_id, ip_address=ip, match_query=True,
    )
    return {"results": results, "search": state(conn, viewer)}


def _filter(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, items: list[dict],
            info: dict[str, dict]) -> list[dict]:
    """What a result may show, without what the person mustn't see."""
    blocked = BLOCKED.ids(conn, "channel")
    blocked_categories = BLOCKED.ids(conn, "category")
    policy = StreamPolicy(conn)
    statuses = kids.asked(conn, viewer, "channel")
    out = []
    for item in items:
        channel_id = item["id"]
        channel = info.get(channel_id)
        if channel is None or channel_id in blocked:
            # No labels read for it: left out, as if the call had failed.
            continue
        live = item.get("is_live") is True
        category = channel.get("game_id") or item.get("game_id") or None
        if live and (category in blocked_categories
                     or policy.refused_labels(_person(viewer), channel_id,
                                              label_ids(channel.get("content_classification_labels")))):
            continue
        out.append({
            "channel_id": channel_id,
            "login": item["broadcaster_login"],
            "display_name": str(item.get("display_name") or item["broadcaster_login"])[:100],
            "picture_url": pictures.checked(item.get("thumbnail_url")),
            "no_category": live and category is None,
            "approved": SCOPE.approved_for(conn, "channel", channel_id, viewer.device),
            "asked": statuses.get(channel_id),
        })
    return out


def _add_about(client: helix.HelixClient, results: list[dict], user_id: int, device_id: int) -> None:
    """Each result's About text and offline banner, in one call for the
    page. They are the streamer's own words and picture; React shows the
    text as plain text, so a link in it can't be followed."""
    users: dict[str, dict] = {}
    if results:
        try:
            answer = client.get("users", [("id", r["channel_id"]) for r in results], purpose="search",
                                user_id=user_id, device_id=device_id)
            users = {u["id"]: u for u in answer.get("data") or []
                     if isinstance(u, dict) and isinstance(u.get("id"), str)}
        except helix.HelixError:
            # Only extra detail: the results are shown without it.
            users = {}
    for result in results:
        user = users.get(result["channel_id"], {})
        about = " ".join(str(user.get("description") or "").split())[:ABOUT_LEN]
        banner = pictures.checked(user.get("offline_image_url"))
        result["about"] = about or None
        result["banner_url"] = banner


def ask_for_channel(conn: sqlite3.Connection, viewer: watch_viewer.Viewer, channel_id: str) -> Notice:
    """A request to approve a channel search showed. Its name and picture
    are what search stored, never the request's."""
    if not state(conn, viewer)["enabled"]:
        raise ServiceError("twitch.search.disabled", "Twitch search isn't turned on for you.", status=403)

    def lookup(_conn, _kind, target_id):
        row = conn.execute("SELECT login, display_name, picture_url FROM tw_search_items WHERE channel_id = ?",
                           (target_id,)).fetchone() if _CHANNEL_ID.fullmatch(target_id) else None
        if row is None:
            return None
        return {"title": row["display_name"], "channel_id": target_id, "channel_title": row["display_name"],
                "thumbnail_url": row["picture_url"], "login": row["login"], "labels": None, "category_id": None,
                "category_name": None}

    def refuse(_conn, _viewer, _kind, target_id, _target):
        if BLOCKED.has(conn, "channel", target_id):
            raise ServiceError("watch.request.blocked", "A parent has blocked that, so it can't be asked for.",
                               status=403)
        if SCOPE.approved_for(conn, "channel", target_id, viewer.device):
            raise ServiceError("watch.request.already_approved", "You can already watch that.", status=409)

    return curated_requests.create(conn, REQUESTS, viewer, "channel", channel_id, lookup=lookup, refuse=refuse)
