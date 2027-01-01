#!/usr/bin/env python3
"""The frequent live check (internal #171): which streams are on air now.

The catalogue sync (yt_sync.py) loads a channel's streams every few
hours. Between syncs, this reads the newest page of each streaming
channel's live playlist and looks again at every stream stored as live or
upcoming, so the Watch page's "Live now" stays current. Only channels with
their live streams switched on that have ever streamed are checked.

It runs every CHECK_EVERY_SECONDS, and sooner when the Watch page asks
(LIVE_CHECK_REQUESTED_SETTING) and the last check is over
REQUESTED_AFTER_SECONDS old. Each check costs about one unit per channel.
It is the first thing to stop when quota runs short: past
STOP_AT_PERCENT of the day's units, nothing until the reset.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone

import db
import integration_registry
import yt_api
import yt_policy
import yt_sync
from periodic import PeriodicTask

log = logging.getLogger(__name__)


class LiveCheck:
    """Decides when a check is due, and runs one."""

    TICK_SECONDS = 60.0
    CHECK_EVERY_SECONDS = 15 * 60
    REQUESTED_AFTER_SECONDS = 5 * 60
    STOP_AT_PERCENT = 80

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def due(self, now: datetime | None = None) -> bool:
        """Whether a check should run now: the interval has passed, or the
        Watch page asked since the last one and that one is a few minutes
        old."""
        now = now or datetime.now(timezone.utc)
        checked = self._setting_time(yt_policy.LIVE_CHECKED_SETTING)

        if checked is None:
            return True

        age = (now - checked).total_seconds()
        if age >= self.CHECK_EVERY_SECONDS:
            return True

        requested = self._setting_time(yt_policy.LIVE_CHECK_REQUESTED_SETTING)
        return requested is not None and requested > checked and age >= self.REQUESTED_AFTER_SECONDS

    def allowed(self) -> bool:
        """The integration is on, has a key, and today's quota has room."""
        conn = self._conn

        if not integration_registry.enabled(conn, integration_registry.YOUTUBE) or not yt_api.is_configured(conn):
            return False
        if yt_api.is_exhausted(conn):
            return False

        limit = yt_api.daily_limit(conn)
        return limit > 0 and yt_api.units_used(conn) * 100 < limit * self.STOP_AT_PERCENT

    def run(self) -> dict[str, int]:
        """One check. Returns how many channels were read, new streams
        stored, and streams whose state was looked at again. Raises
        yt_api.YouTubeApiError."""
        conn = self._conn
        summary = {"channels": 0, "new_streams": 0, "refreshed": 0}
        db.set_setting(conn, yt_policy.LIVE_CHECKED_SETTING, db.now_iso())

        for channel_id in self._streaming_channels():
            known = {r[0] for r in conn.execute("SELECT video_id FROM yt_videos WHERE channel_id = ?", (channel_id,))}
            ids, _ = yt_api.playlist_video_ids(conn, yt_sync.LIVE.playlist(channel_id))
            summary["new_streams"] += yt_sync.store_page(conn, ids, yt_sync.LIVE, known)
            summary["channels"] += 1

        summary["refreshed"] = self._refresh_on_air()
        return summary

    def _streaming_channels(self) -> list[str]:
        return [r[0] for r in self._conn.execute(
            "SELECT c.channel_id FROM yt_channels c JOIN yt_channel_live l ON l.channel_id = c.channel_id "
            "WHERE c.include_live = 1 AND l.streams = 1 ORDER BY c.channel_id"
        )]

    def _refresh_on_air(self) -> int:
        """Look again at every stream stored as live or upcoming: it may
        have started or ended. One YouTube no longer returns (cancelled,
        deleted or made private) is marked ended and not embeddable."""
        conn = self._conn
        # Streams of channels with live on, and streams approved one by
        # one (a kid asked for a single stream, internal #310).
        ids = [r[0] for r in conn.execute(
            "SELECT v.video_id FROM yt_videos v JOIN yt_channels c ON c.channel_id = v.channel_id "
            "WHERE v.live_state IN ('live', 'upcoming') AND (c.include_live = 1 OR v.everyone = 1 "
            f"OR v.video_id IN ({yt_sync._DIRECT_VIDEOS})) ORDER BY v.video_id"
        )]

        if not ids:
            return 0

        rows = yt_api.get_videos(conn, ids, purpose="sync")

        for row in rows:
            yt_api.upsert_video(conn, row)

        gone = sorted(set(ids) - {row["video_id"] for row in rows})
        conn.executemany(
            "UPDATE yt_videos SET live_state = 'ended', embeddable = 0, last_synced_at = ? WHERE video_id = ?",
            [(db.now_iso(), video_id) for video_id in gone],
        )

        return len(rows)

    def _setting_time(self, key: str) -> datetime | None:
        raw = db.get_setting(self._conn, key)

        try:
            parsed = datetime.fromisoformat(raw) if raw else None
        except ValueError:
            return None

        if parsed is not None and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @classmethod
    def run_loop(cls, on_error=None, on_success=None) -> PeriodicTask:
        """Start checking on its own thread until the returned task's stop()."""
        def task(conn: sqlite3.Connection) -> None:
            check = cls(conn)
            if not check.due() or not check.allowed():
                return

            summary = check.run()
            if summary["channels"] or summary["refreshed"]:
                log.info("youtube live check: %s", summary)

        return PeriodicTask.with_connection(
            cls.TICK_SECONDS, task, thread_name="yt-live", on_error=on_error, on_success=on_success
        )
