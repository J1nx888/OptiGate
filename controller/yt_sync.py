#!/usr/bin/env python3
"""YouTube catalogue sync for the Curated stage (the internal design notes
youtube-curated.md, "Catalogue sync").

Keeps yt_videos current for every approved channel, refreshes stored
metadata before YouTube's 30-day limit, prunes what expires, and warns on
the Events page as the day's API quota fills. Runs on its own background
thread in the controller (controller/main.py), checking every
CHECK_INTERVAL_SECONDS whether a sync is due -- the interval is an admin
setting (yt_sync_interval_hours), read every tick so a change applies
without a restart, like network_sweep.py.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass

import db
import integration_registry
import system_events
import yt_api
import yt_policy
from periodic import PeriodicTask, Throttle

log = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 300.0
PRUNE_INTERVAL_SECONDS = 3600.0   # every check took the write lock to delete nothing (internal #166)
SLOW_INTERVAL_HOURS = 6          # sync interval once the day's quota is 90 % used
SLOW_DOWN_PERCENT = 90
BACKFILL_PAGES_PER_RUN = 10      # older videos loaded per channel, per kind, per run: 500
BACKFILL_MAX_PERCENT = 50        # loading older videos waits for tomorrow past this much quota
FIRST_SYNC_PAGES = 4             # a new channel's first pages load whatever the quota use
REFRESH_AFTER_DAYS = 25          # well inside YouTube's 30-day limit on stored API data
REFRESH_VIDEOS_PER_RUN = yt_api.BATCH * 20   # keeps up with full channels (internal #158)
HISTORY_DAYS = 30
SEARCH_CACHE_HOURS = 24
_DAY = 24 * 60 * 60

# Directly approved video ids (any scope), for the SQL below.
_DIRECT_VIDEOS = (
    "SELECT video_id FROM yt_video_users UNION SELECT video_id FROM yt_video_groups "
    "UNION SELECT video_id FROM yt_video_devices"
)


@dataclass(frozen=True)
class PlaylistKind:
    """One of a channel's playlists the sync reads, and where it saves
    its place in it: UULF<rest> (regular videos) and UUSH<rest> (Shorts)
    in yt_channel_backfill, UULV<rest> (live streams, internal #171) in
    yt_channel_live."""

    prefix: str
    is_short: int
    live: bool = False

    def playlist(self, channel_id: str) -> str:
        return self.prefix + channel_id[2:]

    def cursor(self, conn: sqlite3.Connection, channel_id: str) -> sqlite3.Row | None:
        if self.live:
            return conn.execute(
                "SELECT page_token, done FROM yt_channel_live WHERE channel_id = ?", (channel_id,)
            ).fetchone()

        return conn.execute(
            "SELECT page_token, done FROM yt_channel_backfill WHERE channel_id = ? AND is_short = ?",
            (channel_id, self.is_short),
        ).fetchone()

    def save(self, conn: sqlite3.Connection, channel_id: str, token: str | None) -> None:
        if self.live:
            conn.execute(
                "INSERT INTO yt_channel_live (channel_id, page_token, done, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(channel_id) DO UPDATE SET page_token = excluded.page_token, "
                "done = excluded.done, updated_at = excluded.updated_at",
                (channel_id, token, int(token is None), db.now_iso()),
            )
            return

        conn.execute(
            "INSERT OR REPLACE INTO yt_channel_backfill (channel_id, is_short, page_token, done, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (channel_id, self.is_short, token, int(token is None), db.now_iso()),
        )

    def reset(self, conn: sqlite3.Connection, channel_id: str) -> None:
        """Start again from the newest page on the next run."""
        if self.live:
            conn.execute("DELETE FROM yt_channel_live WHERE channel_id = ?", (channel_id,))
            return

        conn.execute(
            "DELETE FROM yt_channel_backfill WHERE channel_id = ? AND is_short = ?", (channel_id, self.is_short)
        )

    def count(self, conn: sqlite3.Connection, channel_id: str) -> int:
        """How many of this kind are cached: each has its own limit."""
        if self.live:
            return conn.execute(
                "SELECT COUNT(*) FROM yt_videos WHERE channel_id = ? AND live_state IS NOT NULL", (channel_id,)
            ).fetchone()[0]

        return conn.execute(
            "SELECT COUNT(*) FROM yt_videos WHERE channel_id = ? AND is_short = ? AND live_state IS NULL",
            (channel_id, self.is_short),
        ).fetchone()[0]


REGULAR = PlaylistKind("UULF", 0)
SHORTS = PlaylistKind("UUSH", 1)
LIVE = PlaylistKind("UULV", 0, live=True)


def store_page(conn: sqlite3.Connection, ids: list[str], kind: PlaylistKind, known: set[str]) -> int:
    """Store one playlist page's videos that aren't cached yet. Returns
    how many were stored. Which playlist a video is in says whether it is
    a stream: a premiere in the uploads playlists is an ordinary upload."""
    cached = [video_id for video_id in ids if video_id in known]

    # A video cached earlier with an unknown kind (e.g. by a play-time
    # lookup whose /shorts/ probe failed) learns it here.
    conn.executemany(
        "UPDATE yt_videos SET is_short = ? WHERE video_id = ? AND is_short IS NULL",
        [(kind.is_short, video_id) for video_id in cached],
    )

    if kind.live:
        conn.executemany(
            "UPDATE yt_videos SET live_state = 'ended' WHERE video_id = ? AND live_state IS NULL",
            [(video_id,) for video_id in cached],
        )
    else:
        conn.executemany(
            "UPDATE yt_videos SET live_state = NULL WHERE video_id = ? AND live_state = 'ended'",
            [(video_id,) for video_id in cached],
        )

    stored = 0
    new = [video_id for video_id in ids if video_id not in known]

    for row in yt_api.get_videos(conn, new, purpose="sync"):
        row["is_short"] = kind.is_short

        if kind.live:
            row["live_state"] = row.get("live_state") or "ended"
        elif row.get("live_state") == "ended":
            row["live_state"] = None

        yt_api.upsert_video(conn, row)
        stored += 1

    known.update(ids)
    return stored


def _video_limit(conn: sqlite3.Connection) -> int:
    return yt_policy.int_setting(conn, yt_policy.CHANNEL_VIDEO_LIMIT_SETTING)


def _sync_front(conn: sqlite3.Connection, playlist: str, kind: PlaylistKind, known: set[str]) -> int:
    """Store the uploads newer than what's cached. The playlist is newest
    first: once a page reaches a cached video, the rest is older still."""
    stored = 0
    token = None

    for _ in range(_video_limit(conn) // yt_api.BATCH):
        ids, token = yt_api.playlist_video_ids(conn, playlist, token)
        reached_cached = any(video_id in known for video_id in ids)
        stored += store_page(conn, ids, kind, known)

        if not token or reached_cached:
            break

    return stored


def _backfill(
    conn: sqlite3.Connection, channel_id: str, kind: PlaylistKind, known: set[str], cursor: sqlite3.Row | None,
) -> int:
    """Load the next few pages of a channel's older videos (internal #158), saving
    the place after every page so a restart carries on from there. Stops at
    the admin's limit for this kind, and for the day once quota use passes
    BACKFILL_MAX_PERCENT -- except a channel's first pages, so a new
    approval is never left empty."""
    stored = 0
    token = cursor["page_token"] if cursor is not None else None
    playlist = kind.playlist(channel_id)

    for page in range(BACKFILL_PAGES_PER_RUN):
        first_pages = cursor is None and page < FIRST_SYNC_PAGES
        if not first_pages and _percent_used(conn) >= BACKFILL_MAX_PERCENT:
            break
        if kind.count(conn, channel_id) >= _video_limit(conn):
            break

        try:
            ids, token = yt_api.playlist_video_ids(conn, playlist, token)
        except yt_api.ApiHttpError as exc:
            if exc.status != 400 or not token:
                raise
            # YouTube no longer accepts the saved token: start again from
            # the front on the next run (cached pages cost one unit each).
            kind.reset(conn, channel_id)
            break

        stored += store_page(conn, ids, kind, known)
        kind.save(conn, channel_id, token)

        if token is None:
            break

    return stored


def sync_channel(conn: sqlite3.Connection, channel: sqlite3.Row) -> int:
    """Fetch an approved channel's new uploads, then more of its older
    videos until the whole channel is loaded. Live streams only while the
    channel's are on. Returns the number of new videos stored. Raises
    yt_api.YouTubeApiError."""
    channel_id = channel["channel_id"]
    known = {r[0] for r in conn.execute("SELECT video_id FROM yt_videos WHERE channel_id = ?", (channel_id,))}
    stored = 0

    for kind in (REGULAR, SHORTS, LIVE):
        if kind.live and not channel["include_live"]:
            continue

        cursor = kind.cursor(conn, channel_id)

        # Not started yet: the backfill itself begins at the newest page.
        if cursor is not None:
            stored += _sync_front(conn, kind.playlist(channel_id), kind, known)

        if cursor is None or not cursor["done"]:
            stored += _backfill(conn, channel_id, kind, known, cursor)

    if channel["include_live"]:
        # Only a channel that has streamed gets the frequent live check.
        conn.execute(
            "UPDATE yt_channel_live SET streams = 1 WHERE channel_id = ? AND EXISTS "
            "(SELECT 1 FROM yt_videos WHERE channel_id = ? AND live_state IS NOT NULL)",
            (channel_id, channel_id),
        )

    conn.execute(
        "UPDATE yt_channels SET last_synced_at = ?, sync_error = NULL WHERE channel_id = ?",
        (db.now_iso(), channel_id),
    )
    return stored


def refresh_stale(conn: sqlite3.Connection) -> int:
    """Re-fetch metadata for catalogue videos last synced over
    REFRESH_AFTER_DAYS ago (oldest first, at most REFRESH_VIDEOS_PER_RUN).
    A video YouTube no longer returns (deleted or made private) is marked
    not embeddable, so the Watch page stops offering it. Returns how many
    were refreshed."""
    ids = [r[0] for r in conn.execute(
        "SELECT video_id FROM yt_videos WHERE last_synced_at < ? AND (everyone = 1 "
        "OR channel_id IN (SELECT channel_id FROM yt_channels) "
        f"OR video_id IN ({_DIRECT_VIDEOS})) ORDER BY last_synced_at LIMIT ?",
        (db.iso_secs_ago(REFRESH_AFTER_DAYS * _DAY), REFRESH_VIDEOS_PER_RUN),
    )]
    if not ids:
        return 0
    rows = yt_api.get_videos(conn, ids, purpose="sync")
    for row in rows:
        yt_api.upsert_video(conn, row)
    gone = set(ids) - {row["video_id"] for row in rows}
    conn.executemany(
        "UPDATE yt_videos SET embeddable = 0, last_synced_at = ? WHERE video_id = ?",
        [(db.now_iso(), video_id) for video_id in sorted(gone)],
    )
    return len(rows)


def prune(conn: sqlite3.Connection) -> None:
    """Delete what has expired. Approved content is never pruned."""
    retention = yt_policy.int_setting(conn, yt_policy.SEARCH_RETENTION_SETTING)
    history_cutoff = db.iso_secs_ago(HISTORY_DAYS * _DAY)
    conn.execute("DELETE FROM yt_search_items WHERE last_seen_at < ?", (db.iso_secs_ago(retention * _DAY),))
    conn.execute(
        "DELETE FROM yt_search_cache WHERE fetched_at < ?", (db.iso_secs_ago(SEARCH_CACHE_HOURS * 60 * 60),)
    )
    conn.execute("DELETE FROM yt_watch_events WHERE ts < ?", (history_cutoff,))
    conn.execute("DELETE FROM yt_searches WHERE ts < ?", (history_cutoff,))
    conn.execute("DELETE FROM yt_api_calls WHERE ts < ?", (history_cutoff,))
    conn.execute(
        "DELETE FROM yt_requests WHERE status <> 'pending' AND decided_at < ?", (history_cutoff,)
    )
    conn.execute(
        "DELETE FROM yt_videos WHERE everyone = 0 AND last_synced_at < ? "
        "AND channel_id NOT IN (SELECT channel_id FROM yt_channels) "
        f"AND video_id NOT IN ({_DIRECT_VIDEOS})",
        (history_cutoff,),
    )


def _percent_used(conn: sqlite3.Connection) -> int:
    limit = yt_api.daily_limit(conn)
    return (yt_api.units_used(conn) * 100) // limit if limit else 100


# Flags stored in QUOTA_ALERT_SETTING ("<quota day>:<flags>"): which of
# today's two warnings were already logged.
_ALERT_SEARCHES = "s"
_ALERT_UNITS = "u"


def check_quota_alerts(conn: sqlite3.Connection) -> None:
    """One Events entry per warning per quota day: when the day's search
    allowance is spent (live searches pause), and when the other requests'
    units pass SLOW_DOWN_PERCENT (the sync slows). Google counts the two
    separately, so each has its own warning."""
    day = yt_api.quota_day()
    stored_day, _, stored_flags = (db.get_setting(conn, yt_policy.QUOTA_ALERT_SETTING, "") or "").partition(":")
    flags = stored_flags if stored_day == day else ""
    new = flags
    if _ALERT_SEARCHES not in flags and yt_api.searches_used(conn) >= yt_api.search_limit(conn):
        new += _ALERT_SEARCHES
        system_events.log_event(
            conn, "yt_quota", "info",
            f"Today's {yt_api.search_limit(conn)} YouTube searches are used up. Live YouTube searches are "
            "paused (saved results still work) until midnight Pacific time.",
        )
    percent = _percent_used(conn)
    if _ALERT_UNITS not in flags and percent >= SLOW_DOWN_PERCENT:
        new += _ALERT_UNITS
        system_events.log_event(
            conn, "yt_quota", "info",
            f"YouTube API quota {percent}% used today. The catalogue sync slows to every "
            f"{SLOW_INTERVAL_HOURS} hours.",
        )
    if new != flags:
        db.set_setting(conn, yt_policy.QUOTA_ALERT_SETTING, f"{day}:{new}")


def sync_once(conn: sqlite3.Connection) -> dict[str, int]:
    """Sync every approved channel (least recently synced first), then
    refresh stale metadata. Raises RuntimeError at the end if anything
    failed -- after recording each channel's error and keeping whatever
    did succeed -- so the Events page shows the failure."""
    summary = {"channels": 0, "new_videos": 0, "refreshed": 0, "failed": 0}
    if not integration_registry.enabled(conn, integration_registry.YOUTUBE) or not yt_api.is_configured(conn) or yt_api.is_exhausted(conn):
        return summary
    first_error: Exception | None = None
    channels = conn.execute(
        "SELECT * FROM yt_channels ORDER BY last_synced_at IS NOT NULL, last_synced_at"
    ).fetchall()
    for channel in channels:
        try:
            summary["new_videos"] += sync_channel(conn, channel)
            summary["channels"] += 1
        except yt_api.QuotaExceeded as exc:
            first_error = first_error or exc
            summary["failed"] += 1
            break
        except yt_api.YouTubeApiError as exc:
            first_error = first_error or exc
            summary["failed"] += 1
            conn.execute(
                "UPDATE yt_channels SET sync_error = ? WHERE channel_id = ?",
                (str(exc)[:200], channel["channel_id"]),
            )
    if not yt_api.is_exhausted(conn):
        try:
            summary["refreshed"] = refresh_stale(conn)
        except yt_api.YouTubeApiError as exc:
            first_error = first_error or exc
    db.set_setting(conn, yt_policy.LAST_SYNC_SETTING, db.now_iso())
    if first_error is not None:
        db.set_setting(conn, yt_policy.LAST_SYNC_ERROR_SETTING, str(first_error)[:300])
        raise RuntimeError(f"{summary['failed'] or 1} YouTube sync step(s) failed: {first_error}")
    conn.execute("DELETE FROM settings WHERE key = ?", (yt_policy.LAST_SYNC_ERROR_SETTING,))
    return summary


def _run_now_requested(conn: sqlite3.Connection, state: dict[str, object]) -> bool:
    """The dashboard's "Sync now" writes a fresh timestamp; each new value
    is consumed exactly once (network_sweep.py's pattern)."""
    requested = db.get_setting(conn, yt_policy.SYNC_RUN_NOW_SETTING, "") or ""
    if not requested or requested == state.get("last_run_now"):
        return False
    state["last_run_now"] = requested
    return True


def _interval_seconds(conn: sqlite3.Connection) -> float:
    hours = yt_policy.int_setting(conn, yt_policy.SYNC_INTERVAL_SETTING)
    if _percent_used(conn) >= SLOW_DOWN_PERCENT:
        hours = max(hours, SLOW_INTERVAL_HOURS)
    return hours * 60 * 60


def run_loop(on_error=None, on_success=None) -> PeriodicTask:
    """Start the loop on its own thread until the returned task's stop().
    Snapshots the current "Sync now" value first, on this thread, so an old
    click isn't mistaken for a new one after a restart (network_sweep.py)."""
    state: dict[str, object] = {}
    prune_due = Throttle(PRUNE_INTERVAL_SECONDS)
    seed = db.get_conn()
    try:
        db.init_db_once(seed)
        state["last_run_now"] = db.get_setting(seed, yt_policy.SYNC_RUN_NOW_SETTING, "") or ""
    finally:
        seed.close()

    def task() -> None:
        conn = state.get("conn")
        if conn is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            state["conn"] = conn
        if prune_due.due():
            prune(conn)

        check_quota_alerts(conn)
        manual = _run_now_requested(conn, state)
        last = state.get("last_sync_monotonic")
        if not manual and isinstance(last, float) and time.monotonic() - last < _interval_seconds(conn):
            return
        state["last_sync_monotonic"] = time.monotonic()
        summary = sync_once(conn)
        log.info("youtube sync: %s%s", summary, " (manual)" if manual else "")
        if manual:
            system_events.log_event(
                conn, "yt_sync", "info",
                f"YouTube sync complete: {summary['channels']} channel(s), "
                f"{summary['new_videos']} new video(s), {summary['refreshed']} refreshed.",
            )

    task_ = PeriodicTask(
        CHECK_INTERVAL_SECONDS, task, on_error=on_error, on_success=on_success, thread_name="yt-sync"
    )
    task_.start()
    return task_
