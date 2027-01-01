#!/usr/bin/env python3
"""YouTube integration policy shared by the proxy, the controller and the
dashboard (the internal design notes, internal #139).

Pure decisions over the shared database: whether the integration is
switched on for the household and for a device's person, whether a channel
or video is approved for it, which hosts DNS must deny, and the one domain row the integration
decrypts. The Watch page's origin (the Referer check) is in
watch_origin.py.

The integration is OFF by default and optional (owner decision
2026-10-03): until the household switch (ENABLED_SETTING, read through
integration_registry.enabled(), internal #172) is on, nothing here has any
effect -- no DNS rule, no domain row, no check. Once on, it
applies only to people switched on individually, and only ever touches
YouTube itself: no YouTube Kids host is ever denied. No network I/O: a decision that may need a
lookup takes a `resolver` (common/yt_api.resolve_video) from its caller.

Fail-closed like the rest of the proxy code: a malformed id, an unknown
stage value, an unknown Short -- each resolves to the restrictive answer.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Callable, Optional

import db
import integration_registry
import integration_switch
from curated_scope import CuratedScope, ScopeTables
from curated_tables import BlockList, WatchLog

# The embedded player's host -- the ONLY YouTube host OptiGate decrypts
# (design doc, "Coexistence") -- and YouTube's sites, from the registry
# (integration_registry.Embed). The player's domains row exists only
# while the integration is on and someone is switched on
# (sync_embed_domain()).
_EMBED = integration_registry.get(integration_registry.YOUTUBE).embed
EMBED_HOST = _EMBED.host
EMBED_DOMAIN_PATTERN = _EMBED.domain_pattern

# users.youtube_stage holds this value for a person the integration is
# switched on for, and NULL otherwise. It is the only stage: the earlier
# "off", "kids" and "app" stages were removed (owner decision 2026-10-03),
# and a stored leftover of one of them means "not switched on".
STAGE_CURATED = "curated"
STAGES = (STAGE_CURATED,)

# YouTube Shorts are at most 3 minutes; anything longer is a regular video
# without needing the /shorts/ probe (common/yt_api.probe_is_short).
SHORTS_MAX_SECONDS = 180

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")

# Settings keys. Constant names end in _SETTING so tests/test_backup.py's
# key scan finds them; common/backup.py classifies every one.
ENABLED_SETTING = "yt_enabled"
API_KEY_SETTING = "yt_api_key"
QUOTA_LIMIT_SETTING = "yt_quota_daily_limit"
SEARCH_QUOTA_SETTING = "yt_search_quota_daily"
SYNC_INTERVAL_SETTING = "yt_sync_interval_hours"
SEARCH_RETENTION_SETTING = "yt_search_retention_days"
CHANNEL_VIDEO_LIMIT_SETTING = "yt_channel_video_limit"
QUOTA_EXHAUSTED_SETTING = "yt_quota_exhausted_day"
SEARCH_EXHAUSTED_SETTING = "yt_search_exhausted_day"
QUOTA_ALERT_SETTING = "yt_quota_alert_level"
SYNC_RUN_NOW_SETTING = "yt_sync_run_now_requested_at"
LAST_SYNC_SETTING = "yt_last_sync_at"
LAST_SYNC_ERROR_SETTING = "yt_last_sync_error"
KEY_CHECK_SETTING = "yt_key_check"
LIVE_CHECKED_SETTING = "yt_live_checked_at"
LIVE_CHECK_REQUESTED_SETTING = "yt_live_check_requested_at"

# Admin-editable numbers: (default, minimum, maximum). Google counts
# searches on their own daily allowance (100 by default), separate from the
# units every other request draws on (10,000 by default).
INT_SETTINGS: dict[str, tuple[int, int, int]] = {
    QUOTA_LIMIT_SETTING: (10_000, 100, 1_000_000),
    SEARCH_QUOTA_SETTING: (100, 1, 100_000),
    SYNC_INTERVAL_SETTING: (3, 1, 24),
    SEARCH_RETENTION_SETTING: (5, 1, 30),
    # The most videos of one kind (regular, or Shorts) the sync loads from a
    # channel's back catalogue (internal #158). New uploads are still added past it.
    CHANNEL_VIDEO_LIMIT_SETTING: (5_000, 200, 20_000),
}


def int_setting(conn: sqlite3.Connection, key: str) -> int:
    """One of INT_SETTINGS, parsed and clamped; the default when unset or
    unparseable."""
    default, low, high = INT_SETTINGS[key]
    raw = db.get_setting(conn, key)
    try:
        value = int(raw) if raw is not None else default
    except (TypeError, ValueError):
        value = default
    return min(max(value, low), high)


def is_video_id(value: object) -> bool:
    return isinstance(value, str) and _VIDEO_ID.fullmatch(value) is not None


def is_channel_id(value: object) -> bool:
    return isinstance(value, str) and _CHANNEL_ID.fullmatch(value) is not None


def normalize_stage(value: object) -> str | None:
    """STAGE_CURATED for a person the integration is switched on for, else
    None -- including any other stored value (no CHECK constraint can
    enforce it on a migrated database, see common/db.py)."""
    return value if isinstance(value, str) and value in STAGES else None


def dns_deny_hosts(stage: str | None, bump_ok: bool, blocked_now: bool = False) -> tuple[str, ...]:
    """Host names the DNS policy denies for a device of a switched-on person:
    YouTube's sites, always. The embedded player's host too when the proxy
    can't check embeds on this device (it isn't bump-eligible), or when
    YouTube is blocked for it right now by a category, schedule or domain
    rule (common/yt_block.py) -- either way the Watch page must not play.
    Nothing for anyone else."""
    if stage != STAGE_CURATED:
        return ()
    return _EMBED.dns_deny_hosts(bump_ok, blocked_now)


def effective_stage(conn: sqlite3.Connection, device: sqlite3.Row | None) -> str | None:
    """STAGE_CURATED when the integration is on for the household AND for
    this device's person; else None (not affected). A device with no
    person is never affected (shared devices are out of scope, internal #150).
    Read fresh, so a change applies to the very next request."""
    if device is None or device["id"] is None or not integration_registry.enabled(conn, integration_registry.YOUTUBE):
        return None
    row = conn.execute(
        "SELECT u.youtube_stage AS user_stage FROM devices d JOIN users u ON u.id = d.user_id WHERE d.id = ?",
        (device["id"],),
    ).fetchone()
    return normalize_stage(row["user_stage"]) if row is not None else None


@dataclass(frozen=True)
class UserOptions:
    """A person's Watch-page options. A device with no user gets the
    restrictive defaults: no Shorts from channel approvals, no search."""

    include_shorts: bool = False
    search_enabled: bool = False
    search_daily_limit: int = 0


def user_options(conn: sqlite3.Connection, device: sqlite3.Row) -> UserOptions:
    if device["user_id"] is None:
        return UserOptions()
    row = conn.execute(
        "SELECT yt_include_shorts, yt_search_enabled, yt_search_daily_limit FROM users WHERE id = ?",
        (device["user_id"],),
    ).fetchone()
    if row is None:
        return UserOptions()
    return UserOptions(
        include_shorts=bool(row["yt_include_shorts"]),
        search_enabled=bool(row["yt_search_enabled"]),
        search_daily_limit=max(0, int(row["yt_search_daily_limit"] or 0)),
    )


# YouTube's approval kinds and their tables (curated_scope.py). Public:
# dashboard/services/youtube.py writes approvals with the same tables.
# "live" is who a channel's live streams are on for (internal #310); it counts
# only together with the channel's own approval.
SCOPE = CuratedScope({
    "channel": ScopeTables("yt_channels", "channel_id", "yt_channel_users", "yt_channel_groups", "yt_channel_devices"),
    "video": ScopeTables("yt_videos", "video_id", "yt_video_users", "yt_video_groups", "yt_video_devices"),
    "live": ScopeTables("yt_live_access", "channel_id", "yt_live_users", "yt_live_groups", "yt_live_devices"),
})


def approved_for(conn: sqlite3.Connection, kind: str, target_id: str, device: sqlite3.Row) -> bool:
    """Whether a channel (kind="channel") or a video directly
    (kind="video") is approved for this device: for everyone, its user,
    its group, or the device itself."""
    return SCOPE.approved_for(conn, kind, target_id, device)


def approved_ids(conn: sqlite3.Connection, kind: str, device: sqlite3.Row) -> set[str]:
    """Every channel id (kind="channel") or directly approved video id
    (kind="video") approved for this device."""
    return SCOPE.approved_ids(conn, kind, device)


def channel_content(conn: sqlite3.Connection, channel_id: str) -> tuple[bool, bool]:
    """(regular videos, Shorts): which of an approved channel's content a
    parent approved. (False, False) for a channel that isn't approved."""
    row = conn.execute(
        "SELECT include_videos, include_shorts FROM yt_channels WHERE channel_id = ?", (channel_id,)
    ).fetchone()
    if row is None:
        return False, False
    return bool(row["include_videos"]), bool(row["include_shorts"])


def channel_includes_live(conn: sqlite3.Connection, channel_id: str, device: sqlite3.Row) -> bool:
    """Whether this channel's live streams (live now, upcoming, and
    recordings of past ones; internal #171) are on for this device: for
    everyone, its person, its group or the device itself (internal #310)."""
    return approved_for(conn, "live", channel_id, device)


# The household block list (common/curated_tables.py): a blocked channel
# blocks its videos.
BLOCKED = BlockList("yt_blocked", parent_kind="channel", parent_column="channel_id",
                    parent_title_column="channel_title")
# What the Watch page played: play/pause/end, a progress beat, and
# 'unapproved' from the page's self-check.
WATCH_LOG = WatchLog("yt_watch_events", item_column="video_id",
                     events=("play", "pause", "end", "progress", "unapproved"))


def blocked_ids(conn: sqlite3.Connection, kind: str) -> set[str]:
    """The household block list: channel ids (kind="channel") or video
    ids (kind="video") a parent blocked for everyone."""
    return BLOCKED.ids(conn, kind)


def blocked_by_parent(conn: sqlite3.Connection, video_id: str | None, channel_id: str | None) -> bool:
    """Whether a parent blocked this video, or the channel it is from."""
    return BLOCKED.blocks(conn, "video", video_id, channel_id)


# SQL for "this yt_videos / yt_search_items row isn't on the block list".
NOT_BLOCKED_SQL = BLOCKED.not_blocked_sql("video", "video_id", "channel_id")


@dataclass(frozen=True)
class VideoDecision:
    allowed: bool
    reason: str
    title: Optional[str] = None


Resolver = Callable[[sqlite3.Connection, str], Optional[sqlite3.Row]]


def decide_video(
    conn: sqlite3.Connection, device: sqlite3.Row, video_id: str, *, resolver: Resolver | None = None,
) -> VideoDecision:
    """Whether this device may play this video. Order:

    1. not a well-formed id -> denied, yt_blocked_shape
    1a. on the household block list (the video, or its channel) ->
       denied, yt_blocked_by_parent; checked again once a lookup has
       told us the channel. The block list beats every approval.
    2. directly approved -> allowed, yt_video_approved
    3. unknown to the cache -> `resolver` looks it up (one Data API call,
       common/yt_api.resolve_video) when given; without one, or when it
       finds nothing -> denied, yt_not_approved; when it raises ->
       denied, yt_resolution_failed
    4. its channel isn't approved -> denied, yt_not_approved
    4a. a live stream (live, upcoming, or a past one's recording):
       allowed only when the channel's live streams are on for this
       device, else denied, yt_live_not_included (internal #171, #310)
    5. a Short, unless Shorts are included both for this person and for
       that channel -> denied, yt_short_not_included
    5a. a regular video from a channel approved for its Shorts only ->
       denied, yt_video_not_included
    5b. not yet known to be either: allowed only where both kinds are
       (fail closed), else denied with whichever reason applies
    6. otherwise allowed, yt_channel_approved

    Reasons are access_log reason codes (dashboard/services/report.py)."""
    if not is_video_id(video_id):
        return VideoDecision(False, "yt_blocked_shape")
    video = conn.execute("SELECT * FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()
    title = video["title"] if video is not None else None
    if blocked_by_parent(conn, video_id, video["channel_id"] if video is not None else None):
        return VideoDecision(False, "yt_blocked_by_parent", title)
    if approved_for(conn, "video", video_id, device):
        return VideoDecision(True, "yt_video_approved", title)
    if video is None:
        if resolver is None:
            return VideoDecision(False, "yt_not_approved")
        try:
            video = resolver(conn, video_id)
        except Exception:  # any lookup failure: fail closed, logged by the caller
            return VideoDecision(False, "yt_resolution_failed")
        if video is None:
            return VideoDecision(False, "yt_not_approved")
        title = video["title"]
        if blocked_by_parent(conn, video_id, video["channel_id"]):
            return VideoDecision(False, "yt_blocked_by_parent", title)
    if not approved_for(conn, "channel", video["channel_id"], device):
        return VideoDecision(False, "yt_not_approved", title)
    if video["live_state"] is not None:
        if not channel_includes_live(conn, video["channel_id"], device):
            return VideoDecision(False, "yt_live_not_included", title)
        return VideoDecision(True, "yt_channel_approved", title)
    videos_ok, channel_shorts = channel_content(conn, video["channel_id"])
    shorts_ok = channel_shorts and user_options(conn, device).include_shorts
    if video["is_short"] != 0 and not shorts_ok:
        return VideoDecision(False, "yt_short_not_included", title)
    if video["is_short"] != 1 and not videos_ok:
        return VideoDecision(False, "yt_video_not_included", title)
    return VideoDecision(True, "yt_channel_approved", title)


# ---- the embed domain row ----

def ensure_embed_domain(conn: sqlite3.Connection) -> int:
    """YouTube's player row: integration_switch.ensure_embed_domain()."""
    return integration_switch.ensure_embed_domain(conn, integration_registry.YOUTUBE)


def sync_embed_domain(conn: sqlite3.Connection) -> bool:
    """YouTube's player row follows its switch and its people:
    integration_switch.sync_embed_domain()."""
    return integration_switch.sync_embed_domain(conn, integration_registry.YOUTUBE)
