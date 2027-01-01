"""The Watch page's logic (the internal design notes, "The Watch
page"): who is watching, what they may watch, searching (approved
catalogue, live YouTube, saved results), asking for more, and what
played. Kid-facing: every answer is limited to the viewer's own approvals
and requests, and nothing a request body says is stored as display text
(titles come from OptiGate's own tables)."""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from urllib.parse import quote

import db
import device_identity
import integration_registry as registry
import logging_util
import watch_origin
import yt_api
import yt_block
import yt_policy
import yt_restricted
from services import curated_requests, watch_viewer, youtube_audience
from services.result import Notice, ServiceError, not_found

log = logging.getLogger(__name__)

SEARCH_RESULTS = 25   # YouTube search results per search
CATALOG_ROW = 24
VIDEO_PAGE = 48   # one page of any list that loads more as the viewer scrolls (internal #154)
LIBRARY_ROW = 48  # favorites, and watched before
MAX_QUERY_LEN = 100
MAX_QUERY_WORDS = 6
TODAYS_SEARCHES = 20
SEARCH_CACHE_SECONDS = 24 * 60 * 60
EVENTS = yt_policy.WATCH_LOG.events
# Carrying on where a video was left (internal #160). Below RESUME_MIN_SECONDS
# it simply starts over; within FINISH_TAIL_SECONDS (or the last 5%) of
# the end it counts as finished and starts over next time.
PROGRESS_EVENTS = ("play", "pause", "end", "progress")
RESUME_MIN_SECONDS = 10
FINISH_TAIL_SECONDS = 15
# Asking for live streams (internal #310). A kid's "Check for live streams" on
# a channel whose live streams are off for them: one look reuses another
# for LIVE_LOOK_FRESH_SECONDS, each person gets LIVE_LOOKS_PER_DAY, and
# none is made past LIVE_LOOK_STOP_AT_PERCENT of the day's quota (the
# frequent live check stops at the same point).
ON_AIR = ("live", "upcoming")
LIVE_LOOK_FRESH_SECONDS = 5 * 60
LIVE_LOOKS_PER_DAY = 10
LIVE_LOOK_STOP_AT_PERCENT = 80
# An unanswered request for an upcoming stream lapses this long after its start.
STREAM_REQUEST_GRACE_SECONDS = 24 * 60 * 60
@dataclass(frozen=True)
class Viewer(watch_viewer.Viewer):
    """The shared viewer plus what YouTube's section needs."""
    stage: str | None = None
    options: yt_policy.UserOptions = yt_policy.UserOptions()
    # YouTube is blocked for this device right now by a category, schedule
    # or domain rule (common/yt_block.py): the Watch page is blocked too.
    blocked_now: bool = False
    # What is blocking it, `(kind, name)` from yt_block.block_reason().
    blocked_by: tuple[str, str] | None = None

    @property
    def access(self) -> watch_viewer.Access:
        return watch_viewer.Access(registry.YOUTUBE, self.stage == yt_policy.STAGE_CURATED, self.blocked_by)


watch_viewer.register(watch_viewer.WatchSection(
    key=registry.YOUTUBE,
    switched_on=lambda conn, device: yt_policy.effective_stage(conn, device) == yt_policy.STAGE_CURATED,
    block_reason=yt_block.block_reason,
    not_on=("watch.not_curated", "YouTube on this page isn't turned on for {name}."),
    blocked=("watch.blocked_now", "YouTube isn't available right now."),
))

REQUESTS = curated_requests.RequestTable(
    table="yt_requests",
    # "live": all live streams from an approved channel (internal #310).
    kinds=("video", "channel", "live"),
    copied=("title", "channel_id", "channel_title", "thumbnail_url", "live_state", "live_starts_at"),
    parent=("channel_id", "channel"),
    max_pending=20,
    not_found=lambda: not_found("youtube.request.not_found", "That request no longer exists."),
    already_decided=lambda: ServiceError("youtube.request.already_decided", "That request was already answered.",
                                         status=409),
)


def resolve_viewer(conn, client_ip: str | None) -> Viewer | None:
    base = watch_viewer.resolve_viewer(conn, client_ip)
    if base is None:
        return None
    blocked_by = yt_block.block_reason(conn, base.device)
    return Viewer(
        device=base.device,
        user=base.user,
        bump_ok=base.bump_ok,
        stage=yt_policy.effective_stage(conn, base.device),
        options=yt_policy.user_options(conn, base.device),
        blocked_now=blocked_by is not None,
        blocked_by=blocked_by,
    )


def require_curated(viewer: Viewer | None) -> Viewer:
    return watch_viewer.require_curated(viewer, viewer.access if viewer is not None else None)


# ---- search budget ----

# What uses up one of the day's searches: one that reached YouTube, and
# a video looked up for a link pasted on the Kids Check page.
SPENT_SOURCES = "('live', 'link')"


def live_searches_today(conn, viewer: Viewer) -> int:
    user_id, device_id = viewer.requester
    column, value = ("user_id", user_id) if user_id is not None else ("device_id", device_id)
    row = conn.execute(
        f"SELECT COUNT(*) FROM yt_searches WHERE {column} = ? AND quota_day = ? AND source IN {SPENT_SOURCES}",
        (value, yt_api.quota_day()),
    ).fetchone()
    return int(row[0])


def bonus_today(conn, user_id: int | None) -> int:
    """Extra live searches a parent granted this person for today
    (services/youtube.py add_search_bonus()); 0 on any other day."""
    if user_id is None:
        return 0
    row = conn.execute("SELECT yt_search_bonus, yt_search_bonus_day FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None or row["yt_search_bonus_day"] != yt_api.quota_day():
        return 0
    return max(0, int(row["yt_search_bonus"] or 0))


def todays_searches(conn, viewer: Viewer) -> list[str]:
    """What this viewer already searched YouTube for today, newest first,
    one entry per distinct search that reached YouTube (its answer is kept
    for 24 hours). Opening one again is answered from that copy and uses
    up nothing, so the page shows them to pick from
    (owner request 2026-10-03: don't spend a search on the same thing
    typed slightly differently)."""
    user_id, device_id = viewer.requester
    column, value = ("user_id", user_id) if user_id is not None else ("device_id", device_id)
    seen: dict[str, str] = {}
    for row in conn.execute(
        f"SELECT query, normalized_query FROM yt_searches WHERE {column} = ? AND quota_day = ? "
        "AND source IN ('live', 'cache') ORDER BY id DESC",
        (value, yt_api.quota_day()),
    ):
        seen.setdefault(row["normalized_query"], row["query"])
        if len(seen) >= TODAYS_SEARCHES:
            break
    return list(seen.values())


def search_state(conn, viewer: Viewer) -> dict:
    """What the search box can do right now. `live_available` false means
    searches use saved results; `reason` says why."""
    limit = viewer.options.search_daily_limit + bonus_today(conn, viewer.requester[0])
    remaining = max(0, limit - live_searches_today(conn, viewer))
    reason = None
    if not viewer.options.search_enabled:
        reason = "disabled"
    elif remaining <= 0:
        reason = "daily_limit"
    elif not yt_api.is_configured(conn):
        reason = "not_configured"
    elif yt_api.is_search_exhausted(conn):
        reason = "quota_exhausted"
    return {
        "enabled": viewer.options.search_enabled,
        "daily_limit": limit,
        "remaining_today": remaining,
        "live_available": reason is None,
        "reason": reason,
        "retention_days": yt_policy.int_setting(conn, yt_policy.SEARCH_RETENTION_SETTING),
        "today": todays_searches(conn, viewer) if viewer.options.search_enabled else [],
    }


def me(conn, viewer: Viewer | None, host: str) -> dict:
    """Always answers (no require_curated): the page uses it to explain
    why nothing plays."""
    base = {
        "watch_url": watch_origin.canonical_watch_origin(conn) + "/watch",
        "origin_ok": watch_viewer.origin_ok(conn, host),
        "integrations": watch_viewer.availability(
            conn, viewer, {registry.YOUTUBE: viewer.access} if viewer is not None else None
        ),
    }
    if viewer is None:
        return {**base, "known": False}
    return {
        **base,
        "known": True,
        "name": viewer.name,
        "stage": viewer.stage,
        "bump_ok": viewer.bump_ok,
        "blocked_now": viewer.blocked_now,
        "blocked_by": (
            {"kind": viewer.blocked_by[0], "name": viewer.blocked_by[1]} if viewer.blocked_by else None
        ),
        "include_shorts": viewer.options.include_shorts,
        "search": search_state(conn, viewer),
    }


# ---- the approved catalogue ----

def video_json(row: sqlite3.Row) -> dict:
    return {
        "video_id": row["video_id"], "title": row["title"], "channel_id": row["channel_id"],
        "channel_title": row["channel_title"], "thumbnail_url": row["thumbnail_url"],
        "published_at": row["published_at"], "duration_seconds": row["duration_seconds"],
        "is_short": row["is_short"], "live_state": row["live_state"], "live_starts_at": row["live_starts_at"],
    }


def _placeholders(values) -> str:
    return ",".join("?" for _ in values) or "NULL"


def _visible_filter(conn, viewer: Viewer, where: str = "", params: tuple = ()) -> tuple[str, tuple]:
    """The WHERE clause, and its values, for the embeddable videos the
    viewer may play: from an approved channel (Shorts and live streams
    only if included) or directly approved."""
    channels = sorted(_kept(conn, viewer, "channel"))
    direct = sorted(_kept(conn, viewer, "video"))
    # Single videos the viewer hid from their own page (internal #155).
    hidden = sorted(youtube_audience.removed_ids(conn, _user_id(viewer), "video"))
    # What each channel is approved for: regular videos, Shorts, or both.
    # Shorts also need the person's own Shorts option.
    content = {
        r["channel_id"]: (bool(r["include_videos"]), bool(r["include_shorts"]))
        for r in conn.execute(
            f"SELECT channel_id, include_videos, include_shorts FROM yt_channels "
            f"WHERE channel_id IN ({_placeholders(channels)})", channels)
    }
    person_shorts = viewer.options.include_shorts
    regular_channels = sorted(c for c, (videos, _) in content.items() if videos)
    shorts_channels = sorted(c for c, (_, shorts) in content.items() if shorts and person_shorts)
    # Live streams are on per person (internal #310), as the proxy checks.
    live_channels = sorted(set(content) & yt_policy.approved_ids(conn, "live", viewer.device))
    # Where both kinds are allowed, a video not yet known to be either shows too.
    both_channels = sorted(set(regular_channels) & set(shorts_channels))
    sql = (
        f"embeddable = 1 AND {yt_policy.NOT_BLOCKED_SQL} AND ("
        f"(channel_id IN ({_placeholders(regular_channels)}) AND is_short = 0 AND live_state IS NULL) "
        f"OR (channel_id IN ({_placeholders(shorts_channels)}) AND is_short = 1 AND live_state IS NULL) "
        f"OR (channel_id IN ({_placeholders(both_channels)}) AND live_state IS NULL) "
        f"OR (channel_id IN ({_placeholders(live_channels)}) AND live_state IS NOT NULL) "
        f"OR video_id IN ({_placeholders(direct)})) "
        # Left out when nothing is hidden: "NOT IN (NULL)" would match no row at all.
        + (f"AND video_id NOT IN ({_placeholders(hidden)})" if hidden else "")
        + (f" AND {where}" if where else "")
    )
    return sql, (*regular_channels, *shorts_channels, *both_channels, *live_channels, *direct, *hidden, *params)


# The columns a list is sorted by. All are in idx_yt_videos_visible, so the
# sort reads only the index.
_SORT_KEYS = "video_id, published_at, live_state, live_starts_at"


def _visible_videos(conn, viewer: Viewer, where: str = "", params: tuple = (), *, limit: int, offset: int = 0,
                    order: str = "published_at DESC") -> list[sqlite3.Row]:
    """One page of the viewer's videos. The keys are sorted first, from the
    index, and only the page's rows are fetched (internal #360): sorting whole
    rows, descriptions and all, read every matching video from the table.
    MATERIALIZED keeps SQLite from folding the two steps back into one."""
    sql, values = _visible_filter(conn, viewer, where, params)
    ids = [r[0] for r in conn.execute(
        f"WITH keys AS MATERIALIZED (SELECT {_SORT_KEYS} FROM yt_videos WHERE {sql}) "
        f"SELECT video_id FROM keys ORDER BY {order} LIMIT ? OFFSET ?", (*values, limit, offset))]
    rows = {r["video_id"]: r for r in conn.execute(
        f"SELECT * FROM yt_videos WHERE video_id IN ({_placeholders(ids)})", ids)}
    # A video the sync pruned between the two statements just drops out.
    return [rows[video_id] for video_id in ids if video_id in rows]


def _visible_count(conn, viewer: Viewer, where: str = "", params: tuple = ()) -> int:
    sql, values = _visible_filter(conn, viewer, where, params)
    return conn.execute(f"SELECT COUNT(*) FROM yt_videos WHERE {sql}", values).fetchone()[0]


def _video_page(conn, viewer: Viewer, where: str, params: tuple, page: int, sort: str) -> dict:
    """One VIDEO_PAGE of the viewer's videos, and the next page's number
    (None at the end)."""
    page = max(0, page)
    rows = _visible_videos(conn, viewer, where, params, limit=VIDEO_PAGE + 1, offset=page * VIDEO_PAGE,
                           order=VIDEO_SORTS.get(sort, VIDEO_SORTS["newest"]))
    return {
        "videos": _add_progress(conn, viewer, [video_json(v) for v in rows[:VIDEO_PAGE]]),
        "next_page": page + 1 if len(rows) > VIDEO_PAGE else None,
    }


def _user_id(viewer: Viewer) -> int | None:
    return viewer.user["id"] if viewer.user is not None else None


def _kept(conn, viewer: Viewer, kind: str) -> set[str]:
    """What is approved for the viewer and still on their Watch page: they
    can take a channel or a directly approved video off it themselves
    (services/youtube_audience.py)."""
    return yt_policy.approved_ids(conn, kind, viewer.device) - youtube_audience.removed_ids(
        conn, _user_id(viewer), kind)


def kept_channels(conn, viewer: Viewer) -> list[sqlite3.Row]:
    """The viewer's approved channels still on their Watch page, by title.
    include_live says whether the channel's live streams are on for the
    viewer (internal #310)."""
    channel_ids = sorted(_kept(conn, viewer, "channel"))
    live_ids = sorted(set(channel_ids) & yt_policy.approved_ids(conn, "live", viewer.device))

    return conn.execute(
        f"SELECT channel_id, title, thumbnail_url, include_shorts, "
        f"channel_id IN ({_placeholders(live_ids)}) AS include_live FROM yt_channels "
        f"WHERE channel_id IN ({_placeholders(channel_ids)}) ORDER BY title COLLATE NOCASE",
        (*live_ids, *channel_ids),
    ).fetchall()


def kept_videos(conn, viewer: Viewer) -> list[sqlite3.Row]:
    """The videos approved for the viewer one by one that can play and are
    still on their Watch page, by title."""
    direct_ids = sorted(_kept(conn, viewer, "video"))

    return conn.execute(
        f"SELECT * FROM yt_videos WHERE embeddable = 1 AND {yt_policy.NOT_BLOCKED_SQL} "
        f"AND video_id IN ({_placeholders(direct_ids)}) ORDER BY title COLLATE NOCASE", direct_ids,
    ).fetchall()


def removed_items(conn, viewer: Viewer) -> dict:
    """What the viewer removed and could put back: still approved for them."""
    channel_ids = sorted(yt_policy.approved_ids(conn, "channel", viewer.device)
                         & youtube_audience.removed_ids(conn, _user_id(viewer), "channel"))
    removed_videos = youtube_audience.removed_ids(conn, _user_id(viewer), "video")
    approved_channels = sorted(yt_policy.approved_ids(conn, "channel", viewer.device))
    # Directly approved videos they removed, plus single videos they hid
    # inside a channel that is still approved for them.
    video_ids = sorted(
        (yt_policy.approved_ids(conn, "video", viewer.device) & removed_videos)
        | {r[0] for r in conn.execute(
            f"SELECT video_id FROM yt_videos WHERE video_id IN ({_placeholders(removed_videos)}) "
            f"AND channel_id IN ({_placeholders(approved_channels)})", (*sorted(removed_videos), *approved_channels))}
    )
    return {
        "channels": [dict(c) for c in conn.execute(
            f"SELECT channel_id, title, thumbnail_url FROM yt_channels WHERE channel_id IN "
            f"({_placeholders(channel_ids)}) ORDER BY title COLLATE NOCASE", channel_ids)],
        "videos": [video_json(v) for v in conn.execute(
            f"SELECT * FROM yt_videos WHERE video_id IN ({_placeholders(video_ids)}) "
            "ORDER BY title COLLATE NOCASE", video_ids)],
    }


def remove_from_page(conn, viewer: Viewer, kind: str, target_id: str) -> Notice:
    return youtube_audience.remove_for(conn, _user_id(viewer), viewer.device, kind, target_id)


def put_back(conn, viewer: Viewer, kind: str, target_id: str) -> Notice:
    return youtube_audience.restore_for(conn, _user_id(viewer), kind, target_id)


# Orders for a list of videos. A video with no known date goes last either way.
VIDEO_SORTS = {
    "newest": "published_at IS NULL, published_at DESC",
    "oldest": "published_at IS NULL, published_at ASC",
}


def _add_progress(conn, viewer: Viewer, videos: list[dict]) -> list[dict]:
    """Add `resume_seconds` (where this viewer left each video; 0 = from
    the start) and `watched` (they finished it) to video dicts."""
    user_id = _user_id(viewer)
    ids = [v["video_id"] for v in videos]
    rows = {} if user_id is None else {
        r["video_id"]: r for r in conn.execute(
            f"SELECT video_id, position_seconds, finished FROM yt_watch_progress WHERE user_id = ? "
            f"AND video_id IN ({_placeholders(ids)})", (user_id, *ids))
    }
    favorites = set() if user_id is None else {
        r[0] for r in conn.execute(
            f"SELECT video_id FROM yt_favorites WHERE user_id = ? AND video_id IN ({_placeholders(ids)})",
            (user_id, *ids))
    }
    for video in videos:
        row = rows.get(video["video_id"])
        video["resume_seconds"] = int(row["position_seconds"]) if row is not None else 0
        video["watched"] = bool(row["finished"]) if row is not None else False
        video["favorite"] = video["video_id"] in favorites
    return videos


def _favorites(conn, viewer: Viewer, order: str) -> list[dict]:
    """The viewer's favorites they may still play (internal #157)."""
    user_id = _user_id(viewer)
    if user_id is None:
        return []
    rows = _visible_videos(conn, viewer, "video_id IN (SELECT video_id FROM yt_favorites WHERE user_id = ?)",
                           (user_id,), limit=LIBRARY_ROW, order=order)
    return [video_json(v) for v in rows]


def _history(conn, viewer: Viewer) -> list[dict]:
    """What the viewer watched, most recent first, limited to what they
    may still play: something since removed or blocked drops out."""
    user_id = _user_id(viewer)
    if user_id is None:
        return []
    ids = [r[0] for r in conn.execute(
        "SELECT video_id FROM yt_watch_progress WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
        (user_id, LIBRARY_ROW * 3))]
    rows = {v["video_id"]: v for v in _visible_videos(
        conn, viewer, f"video_id IN ({_placeholders(ids)})", tuple(ids), limit=len(ids) or 1)}
    return [video_json(rows[i]) for i in ids if i in rows][:LIBRARY_ROW]


def set_favorite(conn, viewer: Viewer, video_id: str, favorite: bool) -> dict:
    """Add a video to the viewer's favorites, or take it out. Only a video
    they may play can be added; taking one out always works."""
    user_id = _user_id(viewer)
    if user_id is None:
        raise ServiceError("watch.favorite.no_person", "Favorites need a person on this device.", status=403)
    if favorite:
        if not video_status(conn, viewer, video_id)["playable"]:
            raise ServiceError("watch.video.not_approved", "That video isn't approved for you.", status=404)
        conn.execute("INSERT OR IGNORE INTO yt_favorites (user_id, video_id, created_at) VALUES (?, ?, ?)",
                     (user_id, video_id, db.now_iso()))
    else:
        conn.execute("DELETE FROM yt_favorites WHERE user_id = ? AND video_id = ?", (user_id, video_id))
    return {"video_id": video_id, "favorite": favorite}


LIVE_CHECK_FRESH_SECONDS = 5 * 60


def request_live_check(conn) -> None:
    """Ask the controller's live check (controller/yt_live.py) to look
    again, so "Live now" is fresh when the page opens. Shared by every
    viewer: nothing is written while the last check is recent or a
    request is already waiting."""
    checked = db.get_setting(conn, yt_policy.LIVE_CHECKED_SETTING) or ""
    requested = db.get_setting(conn, yt_policy.LIVE_CHECK_REQUESTED_SETTING) or ""

    if checked >= db.iso_secs_ago(LIVE_CHECK_FRESH_SECONDS) or requested > checked:
        return

    db.set_setting(conn, yt_policy.LIVE_CHECK_REQUESTED_SETTING, db.now_iso())


def catalog(conn, viewer: Viewer, sort: str = "newest") -> dict:
    """The home page. `sort` orders the videos from all the viewer's
    channels (and the Shorts row): newest first, or oldest first."""
    order = VIDEO_SORTS.get(sort, VIDEO_SORTS["newest"])
    channels = kept_channels(conn, viewer)
    channel_ids = sorted(c["channel_id"] for c in channels)
    approved = kept_videos(conn, viewer)
    request_live_check(conn)
    return {
        "channels": [{key: c[key] for key in ("channel_id", "title", "thumbnail_url")} for c in channels],
        "live": [video_json(v) for v in _visible_videos(
            conn, viewer, HOME_LISTS["live"], limit=CATALOG_ROW, order="live_starts_at DESC")],
        "recent": _add_progress(conn, viewer, [video_json(v) for v in _visible_videos(
            conn, viewer, HOME_LISTS["recent"], limit=CATALOG_ROW, order=order)]),
        "shorts": _add_progress(conn, viewer, [video_json(v) for v in _visible_videos(
            conn, viewer, HOME_LISTS["shorts"], limit=CATALOG_ROW, order=order)])
        if viewer.options.include_shorts else [],
        # How many there are in all: the lists themselves load a page at a time.
        "counts": {
            "recent": _visible_count(conn, viewer, HOME_LISTS["recent"]),
            "shorts": _visible_count(conn, viewer, HOME_LISTS["shorts"]) if viewer.options.include_shorts else 0,
        },
        "approved_videos": _add_progress(conn, viewer, [video_json(v) for v in approved]),
        "favorites": _add_progress(conn, viewer, _favorites(conn, viewer, order)),
        "history": _add_progress(conn, viewer, _history(conn, viewer)),
        # A channel was approved but its videos haven't been fetched yet:
        # the page says so instead of looking empty.
        "syncing": conn.execute(
            f"SELECT 1 FROM yt_channels c WHERE c.last_synced_at IS NULL AND NOT EXISTS "
            f"(SELECT 1 FROM yt_videos v WHERE v.channel_id = c.channel_id) AND c.channel_id IN "
            f"({_placeholders(channel_ids)}) LIMIT 1", channel_ids).fetchone() is not None,
        "removed": removed_items(conn, viewer),
    }


def _require_kept_channel(conn, viewer: Viewer, channel_id: str) -> None:
    if channel_id not in _kept(conn, viewer, "channel"):
        raise ServiceError("watch.channel.not_approved", "That channel isn't approved for you.", status=404)


def channel_videos(conn, viewer: Viewer, channel_id: str, page: int, sort: str = "newest",
                   name: str = "videos") -> dict:
    """A page of one of the channel's lists (CHANNEL_LISTS): its videos,
    past streams included, or its Shorts."""
    if name not in CHANNEL_LISTS:
        raise ServiceError("watch.list.unknown", "That list doesn't exist.", status=404)

    _require_kept_channel(conn, viewer, channel_id)
    channel = conn.execute(
        "SELECT channel_id, title, thumbnail_url, banner_url, last_synced_at IS NOT NULL AS synced "
        "FROM yt_channels WHERE channel_id = ?", (channel_id,)).fetchone()
    banner = channel["banner_url"]
    if banner is None:
        # A channel approved before banners were kept: look it up once
        # (1 quota unit). On a failure the page just shows no banner, and
        # the next visit tries again.
        try:
            banner = yt_api.get_channel_banner(conn, channel_id)
            conn.execute("UPDATE yt_channels SET banner_url = ? WHERE channel_id = ?", (banner, channel_id))
        except yt_api.YouTubeApiError:
            banner = ""
    # Streams on air or coming up head the channel's first page.
    live = [] if page > 0 else [video_json(v) for v in _visible_videos(
        conn, viewer, "channel_id = ? AND live_state IN ('live', 'upcoming')", (channel_id,), limit=CATALOG_ROW,
        order="live_state = 'upcoming', live_starts_at")]

    live_off = not yt_policy.channel_includes_live(conn, channel_id, viewer.device)

    return {
        "channel": {**dict(channel), "synced": bool(channel["synced"]), "banner_url": banner or None,
                    # Off for the viewer: the page offers to look and ask (internal #310).
                    "live_off": live_off,
                    "live_requested": ("live", channel_id) in _pending(conn, viewer)},
        "live": live,
        **_video_page(conn, viewer, f"channel_id = ? AND {CHANNEL_LISTS[name]}", (channel_id,), page, sort),
    }


def channel_summary(conn, viewer: Viewer, channel_id: str, sort: str = "newest") -> dict:
    """How long each of the channel's lists is, and the viewer's favorites
    from it: the channel page's tabs. Small, so it is fetched again
    whenever a favorite changes."""
    _require_kept_channel(conn, viewer, channel_id)
    user_id = _user_id(viewer)
    favorites = [] if user_id is None else [video_json(v) for v in _visible_videos(
        conn, viewer, "channel_id = ? AND video_id IN (SELECT video_id FROM yt_favorites WHERE user_id = ?)",
        (channel_id, user_id), limit=LIBRARY_ROW, order=VIDEO_SORTS.get(sort, VIDEO_SORTS["newest"]))]

    return {
        "counts": {name: _visible_count(conn, viewer, f"channel_id = ? AND {where}", (channel_id,))
                   for name, where in CHANNEL_LISTS.items()},
        "favorites": _add_progress(conn, viewer, favorites),
    }


def _live_look_allowed(conn) -> bool:
    """The YouTube key is set and today's quota has room for a look."""
    if not yt_api.is_configured(conn) or yt_api.is_exhausted(conn):
        return False

    limit = yt_api.daily_limit(conn)
    return limit > 0 and yt_api.units_used(conn) * 100 < limit * LIVE_LOOK_STOP_AT_PERCENT


def _look_for_streams(conn, channel_id: str) -> None:
    """The newest page of the channel's live playlist (1 unit) and those
    videos' current state (1 unit), stored like the sync stores them:
    everything in that playlist is a stream. Raises YouTubeApiError."""
    ids, _ = yt_api.playlist_video_ids(conn, yt_api.live_playlist_id(channel_id), purpose="resolve")

    for row in yt_api.get_videos(conn, ids, purpose="resolve"):
        row["is_short"] = 0
        row["live_state"] = row.get("live_state") or "ended"
        yt_api.upsert_video(conn, row)


def live_streams(conn, viewer: Viewer, channel_id: str) -> dict:
    """A kid's "Check for live streams" on an approved channel whose live
    streams are off for them (internal #310): what is live or coming up, each
    with whether it was asked for already. Looked up only when asked;
    a look from the last few minutes is reused, by anyone."""
    if channel_id not in _kept(conn, viewer, "channel") or yt_policy.blocked_by_parent(conn, None, channel_id):
        raise ServiceError("watch.channel.not_approved", "That channel isn't approved for you.", status=404)

    user_id, device_id = viewer.requester
    fresh = conn.execute(
        "SELECT 1 FROM yt_live_checks WHERE channel_id = ? AND checked_at >= ?",
        (channel_id, db.iso_secs_ago(LIVE_LOOK_FRESH_SECONDS)),
    ).fetchone()

    if fresh is None:
        column, value = ("user_id", user_id) if user_id is not None else ("device_id", device_id)
        used = conn.execute(
            f"SELECT COUNT(*) FROM yt_live_checks WHERE {column} = ? AND checked_at >= ?",
            (value, db.iso_secs_ago(24 * 60 * 60)),
        ).fetchone()[0]
        if used >= LIVE_LOOKS_PER_DAY:
            raise ServiceError("watch.live.limit", "You've checked a lot today. Try again tomorrow.", status=429)
        if not _live_look_allowed(conn):
            raise ServiceError("watch.live.unavailable", "Checking isn't possible right now. Try again later.",
                               status=503)
        try:
            _look_for_streams(conn, channel_id)
        except yt_api.YouTubeApiError:
            raise ServiceError("watch.live.unavailable", "Checking isn't possible right now. Try again later.",
                               status=503) from None
        conn.execute("INSERT INTO yt_live_checks (user_id, device_id, channel_id, checked_at) VALUES (?, ?, ?, ?)",
                     (user_id, device_id, channel_id, db.now_iso()))
        # Only the last day counts towards the cap.
        conn.execute("DELETE FROM yt_live_checks WHERE checked_at < ?", (db.iso_secs_ago(2 * 24 * 60 * 60),))

    pending = _pending(conn, viewer)
    streams = conn.execute(
        f"SELECT * FROM yt_videos WHERE channel_id = ? AND live_state IN ('live', 'upcoming') AND embeddable = 1 "
        f"AND {yt_policy.NOT_BLOCKED_SQL} ORDER BY live_state = 'upcoming', live_starts_at LIMIT ?",
        (channel_id, CATALOG_ROW),
    ).fetchall()
    return {
        "streams": [{**video_json(s), "requested": ("video", s["video_id"]) in pending,
                     "approved": video_status(conn, viewer, s["video_id"])["playable"]} for s in streams],
        "live_requested": ("live", channel_id) in pending,
    }


# A video that is neither streaming now nor waiting to start.
_NOT_ON_AIR = "(live_state IS NULL OR live_state = 'ended')"

# The home page's lists. "recent" (All videos) has past streams' recordings
# too; "live" is what is on air now (internal #171).
HOME_LISTS = {
    "recent": f"is_short = 0 AND {_NOT_ON_AIR}",
    "shorts": "is_short = 1 AND live_state IS NULL",
    "live": "live_state = 'live'",
}

# A channel page's lists, each a tab: the same split as the home page.
CHANNEL_LISTS = {
    "videos": HOME_LISTS["recent"],
    "shorts": HOME_LISTS["shorts"],
}


def home_videos(conn, viewer: Viewer, name: str, page: int, sort: str = "newest") -> dict:
    """A page of a home list: the videos, or the Shorts, of every channel."""
    if name not in HOME_LISTS:
        raise ServiceError("watch.list.unknown", "That list doesn't exist.", status=404)

    if name == "shorts" and not viewer.options.include_shorts:
        return {"videos": [], "next_page": None}

    return _video_page(conn, viewer, HOME_LISTS[name], (), page, sort)


def _like_terms(query: str) -> list[str]:
    words = [w for w in query.lower().split() if w][:MAX_QUERY_WORDS]
    escaped = [w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for w in words]
    return [f"%{w}%" for w in escaped]


def _word_filter(terms: list[str], columns: tuple[str, ...]) -> tuple[str, tuple]:
    """AND over words, OR over columns: every word must appear somewhere."""
    clauses, params = [], []
    for term in terms:
        clauses.append("(" + " OR ".join(f"lower(COALESCE({c}, '')) LIKE ? ESCAPE '\\'" for c in columns) + ")")
        params.extend([term] * len(columns))
    return " AND ".join(clauses), tuple(params)


def normalize_query(text: str) -> str:
    return " ".join((text or "").lower().split())[:MAX_QUERY_LEN]


def search_catalog(conn, viewer: Viewer, query: str, page: int = 0, sort: str = "newest") -> dict:
    terms = _like_terms(normalize_query(query))
    if not terms:
        return {"videos": [], "next_page": None}

    where, params = _word_filter(terms, ("title", "channel_title"))
    return _video_page(conn, viewer, where, params, page, sort)


def video_status(conn, viewer: Viewer, video_id: str) -> dict:
    """Whether the Watch page may embed this video (catalogue only, never
    a lookup). The proxy's check stays the real gate."""
    decision = yt_policy.decide_video(conn, viewer.device, video_id)
    playable = decision.allowed and conn.execute(
        "SELECT 1 FROM yt_videos WHERE video_id = ? AND embeddable = 1", (video_id,)
    ).fetchone() is not None
    # With where the viewer left it, so the page can update one tile
    # instead of fetching its lists again.
    status = _add_progress(conn, viewer, [{"video_id": video_id}])[0]
    return {**status, "playable": playable, "reason": decision.reason}


# How far back a failed video looks for the proxy's Restricted Mode row:
# twice the access log's dedupe window, since tapping the same video again
# within it writes no new row (internal #336).
RESTRICTED_MODE_WINDOW_SECONDS = 2 * logging_util.DEDUPE_WINDOW_SECONDS
# Embed-page rows that don't say which address the device used: a refused
# Referer, and the Watch page's own self-check (record_event()).
_NOT_AN_EMBED_ADDRESS = ("yt_bad_referer", "yt_unapproved_play")


def video_problem(conn, viewer: Viewer, video_id: str) -> dict:
    """Why a video the player failed on may not have played, for the
    player's message (internal #336): whether the proxy saw this device open a
    Watch-page video through YouTube's Restricted Mode address lately.

    True when the device's newest embed-page row within the window is a
    yt_restricted_mode one: the proxy writes it right after the video's
    own row, so any later video opened at YouTube's usual address ends it.
    Only about the caller's own device, and for any video: Restricted Mode
    is a property of the device, and a repeated tap of this video writes
    no row. When unsure (no rows) it says no."""
    if not yt_policy.is_video_id(video_id):
        raise not_found("watch.video.not_found", "There's no such video.")
    row = conn.execute(
        "SELECT reason FROM access_log WHERE device_id = ? AND ts >= ? AND ("
        "reason = ? OR (domain = ? AND path LIKE '/embed/%' AND reason NOT IN (?, ?))"
        ") ORDER BY id DESC LIMIT 1",
        (viewer.device["id"], db.iso_secs_ago(RESTRICTED_MODE_WINDOW_SECONDS), yt_restricted.REASON,
         yt_policy.EMBED_HOST, *_NOT_AN_EMBED_ADDRESS),
    ).fetchone()
    return {"video_id": video_id, "restricted_mode": row is not None and row["reason"] == yt_restricted.REASON}


def video_description(conn, viewer: Viewer, video_id: str) -> dict:
    """The video's own description, for under the player. Only for a
    video the viewer may play. One the catalogue hasn't got yet is looked
    up once (1 quota unit) and kept; when that fails the answer is empty
    and the page shows nothing."""
    if not video_status(conn, viewer, video_id)["playable"]:
        raise ServiceError("watch.video.not_approved", "That video isn't approved for you.", status=404)
    row = conn.execute("SELECT description FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()
    text = row["description"]
    if text is None:
        try:
            rows = yt_api.get_videos(conn, [video_id], purpose="resolve")
        except yt_api.YouTubeApiError:
            return {"video_id": video_id, "description": ""}
        text = (rows[0].get("description") if rows else "") or ""
        conn.execute("UPDATE yt_videos SET description = ? WHERE video_id = ?", (text, video_id))
    return {"video_id": video_id, "description": text}


# ---- YouTube search ----

def _store_results(conn, query: str, results: list[dict]) -> None:
    now = db.now_iso()
    with db.transaction(conn):
        conn.executemany(
            "INSERT INTO yt_search_items (video_id, title, channel_id, channel_title, thumbnail_url, published_at, "
            "last_seen_at) VALUES (:video_id, :title, :channel_id, :channel_title, :thumbnail_url, :published_at, "
            ":now) ON CONFLICT(video_id) DO UPDATE SET title = excluded.title, channel_id = excluded.channel_id, "
            "channel_title = excluded.channel_title, thumbnail_url = excluded.thumbnail_url, "
            "published_at = excluded.published_at, last_seen_at = excluded.last_seen_at",
            [{**r, "now": now} for r in results],
        )
        conn.execute(
            "INSERT INTO yt_search_cache (normalized_query, video_ids, fetched_at) VALUES (?, ?, ?) "
            "ON CONFLICT(normalized_query) DO UPDATE SET video_ids = excluded.video_ids, fetched_at = excluded.fetched_at",
            (query, json.dumps([r["video_id"] for r in results]), now),
        )


def _items(conn, video_ids: list[str]) -> list[dict]:
    rows = {r["video_id"]: dict(r) for r in conn.execute(
        f"SELECT * FROM yt_search_items WHERE video_id IN ({_placeholders(video_ids)})", video_ids)}
    return [rows[v] for v in video_ids if v in rows]


def _saved_results(conn, query: str) -> list[dict]:
    terms = _like_terms(query)
    if not terms:
        return []
    retention = yt_policy.int_setting(conn, yt_policy.SEARCH_RETENTION_SETTING)
    where, params = _word_filter(terms, ("title", "channel_title"))
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM yt_search_items WHERE last_seen_at >= ? AND {where} ORDER BY last_seen_at DESC LIMIT ?",
        (db.iso_secs_ago(retention * 24 * 60 * 60), *params, SEARCH_RESULTS),
    )]


def _pending(conn, viewer: Viewer) -> set[tuple[str, str]]:
    return curated_requests.pending(conn, REQUESTS, viewer)


def _learn_results_from_approved_channels(conn, viewer: Viewer, items: list[dict]) -> None:
    """A search can find a video from a channel already approved for the
    viewer that the sync hasn't loaded (an old one, or one posted since).
    Look those up once, so the page offers Play instead of "Ask". A
    failed lookup changes nothing: the result just keeps its "Ask"."""
    channels = yt_policy.approved_ids(conn, "channel", viewer.device)
    ids = [item["video_id"] for item in items if item["channel_id"] in channels]
    cached = {row[0] for row in conn.execute(
        f"SELECT video_id FROM yt_videos WHERE video_id IN ({_placeholders(ids)})", ids)}
    unknown = [video_id for video_id in ids if video_id not in cached]

    if not unknown:
        return

    try:
        yt_api.resolve_videos(conn, unknown)
    except yt_api.YouTubeApiError:
        log.info("could not look up %d search result(s) from approved channels", len(unknown))


def _annotate(conn, viewer: Viewer, items: list[dict]) -> list[dict]:
    _learn_results_from_approved_channels(conn, viewer, items)
    pending = _pending(conn, viewer)
    # Anything on the household block list never shows in a search.
    blocked_videos = yt_policy.blocked_ids(conn, "video")
    blocked_channels = yt_policy.blocked_ids(conn, "channel")
    ids = [item["video_id"] for item in items]
    live = {r["video_id"]: r for r in conn.execute(
        f"SELECT video_id, live_state, live_starts_at FROM yt_videos WHERE video_id IN ({_placeholders(ids)})", ids)}
    out = []
    for item in items:
        if item["video_id"] in blocked_videos or item["channel_id"] in blocked_channels:
            continue
        out.append({
            "video_id": item["video_id"], "title": item["title"], "channel_id": item["channel_id"],
            "channel_title": item.get("channel_title"), "thumbnail_url": item.get("thumbnail_url"),
            "published_at": item.get("published_at"),
            "live_state": live[item["video_id"]]["live_state"] if item["video_id"] in live else None,
            "live_starts_at": live[item["video_id"]]["live_starts_at"] if item["video_id"] in live else None,
            "approved": video_status(conn, viewer, item["video_id"])["playable"],
            "requested": ("video", item["video_id"]) in pending,
            "channel_requested": ("channel", item["channel_id"]) in pending,
        })
    return _add_progress(conn, viewer, out)


def youtube_search(conn, viewer: Viewer, raw_query: str, *, ip: str | None = None) -> dict:
    if not viewer.options.search_enabled:
        raise ServiceError("watch.search.disabled", "YouTube search isn't turned on for you.", status=403)
    query = normalize_query(raw_query)
    if not query:
        raise ServiceError("watch.search.empty", "Type something to search for.", field="q")
    user_id, device_id = viewer.requester
    cached = conn.execute(
        "SELECT video_ids FROM yt_search_cache WHERE normalized_query = ? AND fetched_at >= ?",
        (query, db.iso_secs_ago(SEARCH_CACHE_SECONDS)),
    ).fetchone()
    if cached is not None:
        source, items = "cache", _items(conn, json.loads(cached["video_ids"]))
    elif search_state(conn, viewer)["live_available"]:
        try:
            results = yt_api.search_videos(conn, query, user_id=user_id, device_id=device_id,
                                           max_results=SEARCH_RESULTS)
            _store_results(conn, query, results)
            source, items = "live", results
        except yt_api.YouTubeApiError:
            source, items = "saved", _saved_results(conn, query)
    else:
        source, items = "saved", _saved_results(conn, query)

    conn.execute(
        "INSERT INTO yt_searches (ts, quota_day, user_id, device_id, query, normalized_query, source, result_count) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (db.now_iso(), yt_api.quota_day(), user_id, device_id, raw_query[:MAX_QUERY_LEN], query, source, len(items)),
    )
    log_user_id, username, log_device_id = device_identity.log_identity_fields(viewer.device, viewer.user)
    logging_util.log_access(
        conn, user_id=log_user_id, username=username, domain="www.youtube.com",
        path="/results?search_query=" + quote(query), allowed=True, reason="yt_search",
        device_id=log_device_id, ip_address=ip, match_query=True,
    )
    return {"source": source, "results": _annotate(conn, viewer, items), "search": search_state(conn, viewer)}


# ---- requests ----

def _request_target(conn, kind: str, target_id: str) -> dict | None:
    """Display fields for a request, from OptiGate's own tables only. A
    request for one stream keeps whether it was live or upcoming when
    asked, and when it starts (internal #310)."""
    if kind == "video":
        row = conn.execute(
            "SELECT video_id AS target_id, title, channel_id, channel_title, thumbnail_url, live_state, "
            "live_starts_at FROM yt_videos WHERE video_id = ? UNION ALL SELECT video_id, title, channel_id, "
            "channel_title, thumbnail_url, NULL, NULL FROM yt_search_items WHERE video_id = ? LIMIT 1",
            (target_id, target_id),
        ).fetchone()
    elif kind == "live":
        row = conn.execute(
            "SELECT channel_id AS target_id, title, channel_id, title AS channel_title, thumbnail_url, "
            "NULL AS live_state, NULL AS live_starts_at FROM yt_channels WHERE channel_id = ?", (target_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT channel_id AS target_id, channel_title AS title, channel_id, channel_title, thumbnail_url, "
            "NULL AS live_state, NULL AS live_starts_at FROM yt_search_items WHERE channel_id = ? UNION ALL "
            "SELECT channel_id, channel_title, channel_id, channel_title, NULL, NULL, NULL FROM yt_videos "
            "WHERE channel_id = ? LIMIT 1", (target_id, target_id),
        ).fetchone()
    if row is None or not row["title"]:
        return None

    target = dict(row)
    # Only a stream on air or coming up is time-sensitive; a recording is an ordinary video.
    if target["live_state"] not in ON_AIR:
        target["live_state"] = target["live_starts_at"] = None
    return target


def _refuse_request(conn, viewer: Viewer, kind: str, target_id: str, target: dict) -> None:
    if yt_policy.blocked_by_parent(conn, target_id if kind == "video" else None, target["channel_id"]):
        raise ServiceError("watch.request.blocked", "A parent has blocked that, so it can't be asked for.",
                           status=403)
    if kind == "video" and video_status(conn, viewer, target_id)["playable"]:
        raise ServiceError("watch.request.already_approved", "You can already watch that.", status=409)
    if kind == "channel" and yt_policy.approved_for(conn, "channel", target_id, viewer.device):
        raise ServiceError("watch.request.already_approved", "You can already watch that.", status=409)
    if kind == "live":
        # A channel's live streams only for a channel the viewer has (internal #310).
        if target_id not in _kept(conn, viewer, "channel"):
            raise ServiceError("watch.request.channel_first", "Ask for the channel first.", status=409)
        if yt_policy.channel_includes_live(conn, target_id, viewer.device):
            raise ServiceError("watch.request.already_approved", "You can already watch that.", status=409)


def create_request(conn, viewer: Viewer, kind: str, target_id: str) -> Notice:
    return curated_requests.create(conn, REQUESTS, viewer, kind, target_id,
                                   lookup=_request_target, refuse=_refuse_request)


# ---- a link pasted on the Kids Check page ----

_LINK_BLOCKED = ("watch.link.blocked", "A parent has blocked that video, so it can't be asked for.")


def linked_video(conn, viewer: Viewer, video_id: str, *, ip: str | None = None) -> dict:
    """The video behind a YouTube link, to ask for from the Kids Check
    page. One OptiGate hasn't seen is looked up on YouTube and uses one
    of the day's searches (owner decision 2026-10-29)."""
    if yt_policy.blocked_by_parent(conn, video_id, None):
        raise ServiceError(*_LINK_BLOCKED, status=403)

    target = _request_target(conn, "video", video_id) or _look_up_link(conn, viewer, video_id, ip)

    if yt_policy.blocked_by_parent(conn, video_id, target["channel_id"]):
        raise ServiceError(*_LINK_BLOCKED, status=403)

    pending = _pending(conn, viewer)
    channel_id = target["channel_id"]

    return {
        "video_id": video_id, "title": target["title"], "channel_id": channel_id,
        "channel_title": target["channel_title"], "thumbnail_url": target["thumbnail_url"],
        "approved": video_status(conn, viewer, video_id)["playable"],
        "requested": ("video", video_id) in pending,
        "channel_approved": yt_policy.approved_for(conn, "channel", channel_id, viewer.device),
        "channel_requested": ("channel", channel_id) in pending,
    }


def _look_up_link(conn, viewer: Viewer, video_id: str, ip: str | None) -> dict:
    state = search_state(conn, viewer)

    if state["reason"] == "daily_limit":
        raise ServiceError("watch.link.limit", "You've used today's searches. Try again tomorrow.", status=429)
    if not state["live_available"]:
        raise ServiceError("watch.link.unavailable",
                           "OptiGate can't look that video up right now. Search for it on the Watch page.",
                           status=503)
    try:
        found = yt_api.resolve_video(conn, video_id)
    except yt_api.YouTubeApiError:
        raise ServiceError("watch.link.unavailable",
                           "OptiGate can't look that video up right now. Search for it on the Watch page.",
                           status=503) from None

    user_id, device_id = viewer.requester
    conn.execute(
        "INSERT INTO yt_searches (ts, quota_day, user_id, device_id, query, normalized_query, source, result_count) "
        "VALUES (?, ?, ?, ?, ?, ?, 'link', ?)",
        (db.now_iso(), yt_api.quota_day(), user_id, device_id, video_id, video_id, int(found is not None)),
    )
    log_user_id, username, log_device_id = device_identity.log_identity_fields(viewer.device, viewer.user)
    logging_util.log_access(
        conn, user_id=log_user_id, username=username, domain="www.youtube.com", path="/watch?v=" + video_id,
        allowed=True, reason="yt_link", device_id=log_device_id, ip_address=ip,
    )
    target = _request_target(conn, "video", video_id) if found is not None else None

    if target is None:
        raise ServiceError("watch.link.not_found", "YouTube has no video at that link.", status=404)
    return target


def expire_stream_requests(conn) -> None:
    """A request for an upcoming stream nobody answered lapses a day after
    the stream's start (internal #310): declined, marked expired, no note. A
    request made while the stream was live stays: its recording can
    still be approved. Writes only when there is something to expire."""
    cutoff = db.iso_secs_ago(STREAM_REQUEST_GRACE_SECONDS)
    where = "status = 'pending' AND live_state = 'upcoming' AND live_starts_at IS NOT NULL AND live_starts_at < ?"
    if conn.execute(f"SELECT 1 FROM yt_requests WHERE {where} LIMIT 1", (cutoff,)).fetchone() is None:
        return

    with db.transaction(conn):
        conn.execute(f"UPDATE yt_requests SET status = 'declined', expired = 1, decided_at = ? WHERE {where}",
                     (db.now_iso(), cutoff))


def list_requests(conn, viewer: Viewer) -> list[dict]:
    expire_stream_requests(conn)
    return [
        {"id": r["id"], "kind": r["kind"], "target_id": r["target_id"], "title": r["title"],
         "channel_title": r["channel_title"], "thumbnail_url": r["thumbnail_url"], "status": r["status"],
         "parent_note": r["parent_note"], "created_at": r["created_at"], "decided_at": r["decided_at"],
         "live_state": r["live_state"], "live_starts_at": r["live_starts_at"], "expired": bool(r["expired"])}
        for r in curated_requests.own_list(conn, REQUESTS, viewer)
    ]


def cancel_request(conn, viewer: Viewer, request_id: int) -> Notice:
    return curated_requests.cancel(conn, REQUESTS, viewer, request_id)


def dismiss_request(conn, viewer: Viewer, request_id: int) -> Notice:
    return curated_requests.dismiss(conn, REQUESTS, viewer, request_id)


def dismiss_answered(conn, viewer: Viewer) -> Notice:
    return curated_requests.dismiss_answered(conn, REQUESTS, viewer)


# ---- what played ----

def _save_progress(conn, user_id: int | None, video_id: str, event: str, position: float | None) -> None:
    """Remember where this person is in this video (internal #160). Only for a
    video the catalogue knows; a report without a position changes
    nothing unless it is the end."""
    if user_id is None or event not in PROGRESS_EVENTS or (position is None and event != "end"):
        return
    video = conn.execute(
        "SELECT duration_seconds, live_state FROM yt_videos WHERE video_id = ?", (video_id,)
    ).fetchone()
    # A stream on air has no place to carry on from.
    if video is None or video["live_state"] in ("live", "upcoming"):
        return
    duration = video["duration_seconds"]
    finished = event == "end" or bool(
        duration and position >= max(duration * 0.95, duration - FINISH_TAIL_SECONDS))
    resume = 0.0 if finished or position < RESUME_MIN_SECONDS else float(position)
    conn.execute(
        "INSERT INTO yt_watch_progress (user_id, video_id, position_seconds, finished, updated_at) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id, video_id) DO UPDATE SET "
        "position_seconds = excluded.position_seconds, finished = excluded.finished, "
        "updated_at = excluded.updated_at",
        (user_id, video_id, resume, int(finished), db.now_iso()),
    )


def record_event(conn, viewer: Viewer, video_id: str, event: str, position: float | None,
                 *, ip: str | None = None) -> None:
    if event not in EVENTS:
        raise ServiceError("watch.event.bad", "Unknown player event.", field="event")
    if not yt_policy.is_video_id(video_id):
        raise ServiceError("watch.event.bad", "Unknown player event.", field="video_id")
    if position is not None and not 0 <= position <= 24 * 60 * 60:
        position = None
    user_id = viewer.user["id"] if viewer.user is not None else None
    yt_policy.WATCH_LOG.record(conn, viewer.device["id"], user_id, video_id, event, position)
    _save_progress(conn, user_id, video_id, event, position)
    if event == "unapproved":
        log_user_id, username, log_device_id = device_identity.log_identity_fields(viewer.device, viewer.user)
        logging_util.log_access(
            conn, user_id=log_user_id, username=username, domain=yt_policy.EMBED_HOST,
            path=f"/embed/{video_id}", allowed=True, reason="yt_unapproved_play", device_id=log_device_id,
            ip_address=ip, series_id=video_id,
        )
