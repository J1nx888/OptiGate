"""Integrations > YouTube (the internal design notes, internal #139): the
household on/off switch, the API key, quota settings, who the integration
is switched on for and their Watch-page options, channel and video
approvals (and removing them in bulk), kids' requests, "Sync now", and API
usage. Used by webapi/youtube.py.

The integration is optional and off by default. While the household switch
is off nothing is enforced and nobody can be switched on; approvals and
per-person choices are kept, so switching it back on restores them.

Lookups on YouTube (a pasted channel or video) happen BEFORE the write
transaction, so a slow or failing API never holds the database lock."""
from __future__ import annotations

import logging
import re
import sqlite3
from collections import defaultdict
from datetime import date, timedelta

import db
import integration_registry
import stored_secrets
import system_events
import watch_origin
import yt_api
import yt_policy
import yt_urls
from integration_categories import CategoryScope
from integration_news import IntegrationNews
from services.admin import display_name as admin_name
from services import curated_requests, youtube_audience, youtube_watch
from services.access import AccessSelection
from services.youtube_watch import REQUESTS
from services.dns_apply import apply_note
from services.patterns import pattern_json
from services.person_devices import PersonDevices
from services.result import Notice, ServiceError, chain, not_found
from services.timefmt import iso_utc, iso_utc_dt

log = logging.getLogger("dashboard")

# A Google API key: "AIza" plus 35 of [0-9A-Za-z_-].
_API_KEY = re.compile(r"AIza[0-9A-Za-z_-]{35}")
# A long-lived public video for checking a new key (videos.list, 1 unit).
KEY_CHECK_VIDEO_ID = "aqz-KE-bpKQ"
SETTING_FIELDS = {
    "quota_daily_limit": yt_policy.QUOTA_LIMIT_SETTING,
    "search_quota_daily": yt_policy.SEARCH_QUOTA_SETTING,
    "sync_interval_hours": yt_policy.SYNC_INTERVAL_SETTING,
    "search_retention_days": yt_policy.SEARCH_RETENTION_SETTING,
    "channel_video_limit": yt_policy.CHANNEL_VIDEO_LIMIT_SETTING,
}
MAX_SEARCH_DAILY_LIMIT = 100
USAGE_HISTORY_DAYS = 14
_DIRECT_VIDEOS = (
    "SELECT video_id FROM yt_video_users UNION SELECT video_id FROM yt_video_groups "
    "UNION SELECT video_id FROM yt_video_devices"
)


# ---- errors ----

def _lookup_error(exc: yt_api.YouTubeApiError) -> ServiceError:
    if isinstance(exc, yt_api.NotConfigured):
        return ServiceError("youtube.api_key.missing", "Add the Google key first.", status=409)
    if isinstance(exc, yt_api.QuotaExceeded):
        return ServiceError(
            "youtube.quota_exceeded",
            "Today's requests to YouTube are used up. Try again after midnight Pacific time.", status=503,
        )
    return ServiceError("youtube.lookup_failed", "Couldn't reach YouTube to look that up. Try again in a minute.",
                        status=502)


def _require_scope(access: AccessSelection) -> None:
    if not (access.is_global or access.is_scoped):
        raise ServiceError("youtube.access.required", "Choose who this is approved for.", field="access")


# ---- the view ----

def _access_map(conn, kind: str) -> dict[str, AccessSelection]:
    root, key, users_t, groups_t, devices_t = yt_policy.SCOPE.tables(kind)
    ids: dict[str, dict[str, set[int]]] = defaultdict(lambda: {"user": set(), "group": set(), "device": set()})
    for table, axis, column in ((users_t, "user", "user_id"), (groups_t, "group", "group_id"),
                                (devices_t, "device", "device_id")):
        for row in conn.execute(f"SELECT {key}, {column} FROM {table}"):
            ids[row[0]][axis].add(row[1])
    everyone = {row[0] for row in conn.execute(f"SELECT {key} FROM {root} WHERE everyone = 1")}
    return {
        target: AccessSelection(target in everyone, frozenset(axes["user"]), frozenset(axes["group"]),
                                frozenset(axes["device"]))
        for target, axes in list(ids.items()) + [(t, {"user": set(), "group": set(), "device": set()})
                                                 for t in everyone - set(ids)]
    }


def _people(conn) -> list[dict]:
    today = yt_api.quota_day()
    searches = dict(conn.execute(
        "SELECT user_id, COUNT(*) FROM yt_searches WHERE quota_day = ? AND source IN "
        f"{youtube_watch.SPENT_SOURCES} GROUP BY user_id",
        (today,),
    ).fetchall())
    devices = PersonDevices(conn).by_user()
    people = []
    for u in conn.execute(
        "SELECT id, display_name, youtube_stage, yt_include_shorts, yt_search_enabled, yt_search_daily_limit, "
        "yt_search_bonus, yt_search_bonus_day FROM users ORDER BY display_name COLLATE NOCASE"
    ):
        people.append({
            "id": u["id"],
            "display_name": u["display_name"],
            "enabled": yt_policy.normalize_stage(u["youtube_stage"]) is not None,
            "include_shorts": bool(u["yt_include_shorts"]),
            "search_enabled": bool(u["yt_search_enabled"]),
            "search_daily_limit": u["yt_search_daily_limit"],
            "searches_today": searches.get(u["id"], 0),
            # Extra live searches granted for today only (add_search_bonus()).
            "search_bonus_today": max(0, u["yt_search_bonus"] or 0) if u["yt_search_bonus_day"] == today else 0,
            "devices": devices[u["id"]],
        })
    return people


def _older_videos(channel) -> str:
    """How far the sync has loaded a channel's back catalogue (internal #158)."""
    if channel["kinds_done"] == 2:
        return "complete"

    if channel["kinds_at_limit"] and channel["kinds_done"] + channel["kinds_at_limit"] == 2:
        return "limit"

    return "loading"


def _categories(conn) -> list[dict]:
    """The categories that carry YouTube's domains, and whether each still blocks YouTube on the Watch page for
    switched-on people (common/integration_categories.py)."""
    scope = CategoryScope(conn, integration_registry.get(integration_registry.YOUTUBE))
    return [{"id": row["id"], "name": row["name"], "blocks": row["id"] not in scope.skipped()}
            for row in scope.categories()]


def set_categories(conn, unticked: set[int]) -> Notice:
    """Which categories stop blocking YouTube's own domains on the Watch page for switched-on people. Only a
    category that carries YouTube's domains can be unticked; any other id is refused."""
    scope = CategoryScope(conn, integration_registry.get(integration_registry.YOUTUBE))
    carrying = {row["id"]: row["name"] for row in scope.categories()}
    if not unticked <= set(carrying):
        raise ServiceError("youtube.categories.unknown", "That category doesn't carry YouTube.", field="unticked")
    before = scope.skipped()
    with db.transaction(conn):
        scope.set_skipped(sorted(unticked))
        if before != frozenset(unticked):
            names = ", ".join(sorted((carrying[i] for i in unticked), key=str.lower)) or "none"
            system_events.log_event(conn, "integrations", "info",
                                    f"Categories not blocking YouTube on the Watch page set to {names} "
                                    f"by {admin_name(conn)}.")
    return chain(Notice("youtube.categories.saved", "Saved which categories block YouTube."), [apply_note(conn)])


def view(conn) -> dict:
    declines = curated_requests.DeclineHistory(conn, REQUESTS)
    channel_access = _access_map(conn, "channel")
    video_access = _access_map(conn, "video")
    live_access_map = _access_map(conn, "live")
    empty = AccessSelection(False)
    return {
        "enabled": integration_registry.enabled(conn, integration_registry.YOUTUBE),
        "api_key_set": yt_api.is_configured(conn),
        # {worked, at} of the last request sent with the key in use, or None.
        "key_check": yt_api.KEY_CHECK.last(conn, yt_api.api_key(conn)),
        "watch_url": watch_origin.canonical_watch_origin(conn) + "/watch",
        "settings": {name: yt_policy.int_setting(conn, key) for name, key in SETTING_FIELDS.items()},
        "setting_limits": {
            name: {"min": yt_policy.INT_SETTINGS[key][1], "max": yt_policy.INT_SETTINGS[key][2]}
            for name, key in SETTING_FIELDS.items()
        },
        "people": _people(conn),
        "categories": _categories(conn),
        "channels": [
            {
                "channel_id": c["channel_id"], "title": c["title"], "handle": c["handle"],
                "thumbnail_url": c["thumbnail_url"], "video_count": c["video_count"],
                "last_synced_at": iso_utc(c["last_synced_at"]), "sync_error": c["sync_error"],
                "include_shorts": bool(c["include_shorts"]),
                "include_videos": bool(c["include_videos"]),
                # Live on for anyone, and for whom (internal #310).
                "include_live": bool(c["include_live"]),
                "live_access": live_access_map.get(c["channel_id"], empty).to_json(),
                "older_videos": _older_videos(c),
                "access": channel_access.get(c["channel_id"], empty).to_json(),
            }
            for c in conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM yt_videos v WHERE v.channel_id = c.channel_id "
                "AND v.embeddable = 1) AS video_count, "
                # Kinds (regular, Shorts) whose older videos are all loaded,
                # and kinds stopped at the limit instead.
                "(SELECT COUNT(*) FROM yt_channel_backfill b WHERE b.channel_id = c.channel_id "
                "AND b.done = 1) AS kinds_done, "
                "(SELECT COUNT(*) FROM yt_channel_backfill b WHERE b.channel_id = c.channel_id "
                "AND b.done = 0 AND (SELECT COUNT(*) FROM yt_videos v WHERE v.channel_id = c.channel_id "
                "AND v.is_short = b.is_short AND v.live_state IS NULL) >= ?) AS kinds_at_limit "
                "FROM yt_channels c ORDER BY c.title COLLATE NOCASE",
                (yt_policy.int_setting(conn, yt_policy.CHANNEL_VIDEO_LIMIT_SETTING),),
            )
        ],
        "videos": [
            {
                "video_id": v["video_id"], "title": v["title"], "channel_title": v["channel_title"],
                "thumbnail_url": v["thumbnail_url"], "is_short": v["is_short"], "embeddable": bool(v["embeddable"]),
                "access": video_access.get(v["video_id"], empty).to_json(),
            }
            for v in conn.execute(
                f"SELECT * FROM yt_videos WHERE everyone = 1 OR video_id IN ({_DIRECT_VIDEOS}) "
                "ORDER BY title COLLATE NOCASE"
            )
        ],
        "requests": [_request_json(r, declines) for r in _parent_requests(conn)],
        # Approvals nobody has on their Watch page any more (kids can take
        # things off their own page): for the parent to remove or keep.
        "unwatched": youtube_audience.unwatched(conn),
        # The household block list (block() / unblock()).
        "blocked": [
            {"kind": b["kind"], "target_id": b["target_id"], "title": b["title"], "channel_id": b["channel_id"],
             "channel_title": b["channel_title"], "created_at": iso_utc(b["created_at"])}
            for b in yt_policy.BLOCKED.entries(conn)
        ],
        "sync": {
            "last_sync_at": iso_utc(db.get_setting(conn, yt_policy.LAST_SYNC_SETTING)),
            "last_error": db.get_setting(conn, yt_policy.LAST_SYNC_ERROR_SETTING),
        },
        "required_domains": [
            {"id": d["id"], **pattern_json(d["pattern"]), "mode": d["mode"], "note": d["note"]}
            for d in conn.execute(
                "SELECT id, pattern, mode, note FROM domains WHERE pattern = ?", (yt_policy.EMBED_DOMAIN_PATTERN,)
            )
        ],
    }


def _request_json(r: sqlite3.Row, declines: curated_requests.DeclineHistory) -> dict:
    return {
        "id": r["id"], "kind": r["kind"], "target_id": r["target_id"], "title": r["title"],
        "channel_id": r["channel_id"], "channel_title": r["channel_title"],
        "thumbnail_url": r["thumbnail_url"], "status": r["status"], "parent_note": r["parent_note"],
        "created_at": iso_utc(r["created_at"]), "decided_at": iso_utc(r["decided_at"]),
        "requester": {"user_id": r["user_id"], "device_id": r["device_id"],
                      "name": r["user_name"] or r["device_name"] or "?"},
        # Declined before, in the last month: for whom and why (internal #170).
        "previous": declines.for_request(r) if r["status"] == "pending" else None,
        # A stream asked for while live or upcoming, and whether an
        # unanswered one lapsed (internal #310).
        "live_state": r["live_state"], "live_starts_at": iso_utc(r["live_starts_at"]),
        "expired": bool(r["expired"]),
    }


def waiting_requests(conn) -> list[dict]:
    """The requests waiting for a parent, for Home; none while YouTube is off."""
    if not integration_registry.enabled(conn, integration_registry.YOUTUBE):
        return []
    declines = curated_requests.DeclineHistory(conn, REQUESTS)
    return [_request_json(r, declines) for r in _parent_requests(conn) if r["status"] == "pending"]


def _parent_requests(conn) -> list[sqlite3.Row]:
    """The parent's list, with lapsed stream requests expired first and
    waiting live requests at the top: they can't wait (internal #310)."""
    youtube_watch.expire_stream_requests(conn)
    rows = curated_requests.parent_list(conn, REQUESTS)

    def urgent(r) -> bool:
        return r["status"] == "pending" and (r["kind"] == "live" or r["live_state"] is not None)

    # A stable sort keeps the newest-first order within each group.
    return sorted(rows, key=lambda r: (r["status"] != "pending", not urgent(r)))


def pending_request_count(conn) -> int:
    """Kids' requests still waiting for a parent, for the sidebar's "!"
    on Integrations -> YouTube (GET /meta). 0 while the integration is off:
    its page doesn't show the Requests card then, so a mark would lead
    nowhere."""
    if not integration_registry.enabled(conn, integration_registry.YOUTUBE):
        return 0
    return curated_requests.pending_count(conn, REQUESTS)


def usage(conn) -> dict:
    today = yt_api.quota_day()
    limit = yt_api.daily_limit(conn)
    used = yt_api.units_used(conn, today)
    first_day = (date.fromisoformat(today) - timedelta(days=USAGE_HISTORY_DAYS - 1)).isoformat()
    history: dict[str, dict[str, int]] = {
        (date.fromisoformat(first_day) + timedelta(days=i)).isoformat(): {p: 0 for p in sorted(yt_api.PURPOSES)}
        for i in range(USAGE_HISTORY_DAYS)
    }
    for row in yt_api.CALLS.units_by_day_and_purpose(conn, first_day):
        if row["quota_day"] in history:
            history[row["quota_day"]][row["purpose"]] = row["units"]
    last_error = yt_api.CALLS.last_error(conn)
    return {
        "quota_day": today,
        "units_used": used,
        "daily_limit": limit,
        "percent": min(100, (used * 100) // limit) if limit else 100,
        "exhausted": yt_api.is_exhausted(conn),
        # Searches are counted on their own allowance (Google's rule).
        "searches_used": yt_api.searches_used(conn, today),
        "search_limit": yt_api.search_limit(conn),
        "search_exhausted": yt_api.is_search_exhausted(conn),
        "next_reset_at": iso_utc_dt(yt_api.next_reset()),
        "by_purpose": history[today],
        "history": [{"day": day, **units} for day, units in history.items()],
        "last_error": None if last_error is None else {
            "ts": iso_utc(last_error["ts"]), "method": last_error["method"], "purpose": last_error["purpose"],
            "outcome": last_error["outcome"], "detail": last_error["detail"],
        },
    }


# ---- API key and settings ----

def set_api_key(conn, key: str) -> Notice:
    key = key.strip()
    if not _API_KEY.fullmatch(key):
        raise ServiceError(
            "youtube.api_key.invalid",
            "That doesn't look like a Google key for YouTube (they start with AIza and are 39 characters).",
            field="api_key",
        )
    previous = stored_secrets.get_secret(conn, yt_policy.API_KEY_SETTING)
    previous_check = yt_api.KEY_CHECK.stored(conn)
    try:
        stored_secrets.set_secret(conn, yt_policy.API_KEY_SETTING, key)
    except stored_secrets.StoredSecretError as exc:
        # Never stored readable instead (internal #176).
        log.error("the YouTube API key could not be encrypted: %s", exc)
        raise ServiceError(
            "youtube.api_key.cannot_store",
            "The key can't be stored safely on this install right now, so it wasn't saved. "
            "The dashboard container's log says why.", status=500,
        ) from None
    try:
        yt_api.call(conn, "videos", {"part": "id", "id": KEY_CHECK_VIDEO_ID}, purpose="approval")
    except yt_api.ApiHttpError as exc:
        if previous:
            stored_secrets.set_secret(conn, yt_policy.API_KEY_SETTING, previous)
        else:
            conn.execute("DELETE FROM settings WHERE key = ?", (yt_policy.API_KEY_SETTING,))
        yt_api.KEY_CHECK.restore(conn, previous_check)
        raise ServiceError(
            "youtube.api_key.rejected",
            "YouTube rejected that key ({reason}). Check that the YouTube Data API v3 is enabled for it.",
            params={"reason": str(exc.reason or exc.status)}, field="api_key",
        ) from None
    except yt_api.YouTubeApiError:
        return Notice("youtube.api_key.saved_unchecked",
                      "Key saved. YouTube couldn't be reached to check it; it's checked on first use.",
                      level="warning")
    return Notice("youtube.api_key.saved", "Key saved and checked.")


def clear_api_key(conn) -> Notice:
    conn.execute("DELETE FROM settings WHERE key = ?", (yt_policy.API_KEY_SETTING,))
    yt_api.KEY_CHECK.restore(conn, None)
    return Notice(
        "youtube.api_key.cleared",
        "Key removed. Approved videos keep playing; approving, looking for new videos and searching stop until a key is added.",
    )


def update_settings(conn, values: dict[str, int]) -> Notice:
    for name, key in SETTING_FIELDS.items():
        _, low, high = yt_policy.INT_SETTINGS[key]
        value = values.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ServiceError("youtube.settings.out_of_range", "Must be between {min} and {max}.",
                               params={"min": low, "max": high}, field=name)
    with db.transaction(conn):
        for name, key in SETTING_FIELDS.items():
            db.set_setting(conn, key, str(values[name]))
    return Notice("youtube.settings.saved", "YouTube settings saved.")


# ---- the household switch and people ----

def set_enabled(conn, enabled: bool) -> Notice:
    """Turn the whole integration on or off. On needs an API key. Off stops
    every effect at once (DNS rules, the embed domain, the Watch page, the
    catalogue sync) but keeps approvals and who was switched on."""
    if enabled and not yt_api.is_configured(conn):
        raise ServiceError("youtube.enable.needs_key", "Add the Google key first.", field="enabled", status=409)
    was = integration_registry.enabled(conn, integration_registry.YOUTUBE)
    with db.transaction(conn):
        db.set_setting(conn, yt_policy.ENABLED_SETTING, "1" if enabled else "0")
        yt_policy.sync_embed_domain(conn)
        if was != enabled:
            # Every switch change is on the Events page (internal #172).
            system_events.log_event(
                conn, "integrations", "info",
                f"YouTube integration switched {'on' if enabled else 'off'} by {admin_name(conn)}.",
            )
    if enabled:
        _request_sync(conn)
        notice = Notice("youtube.enable.on",
                        "YouTube integration is on. Switch it on for the people who should use it.")
    else:
        notice = Notice("youtube.enable.off",
                        "YouTube integration is off. Nothing about YouTube is changed for anyone; "
                        "approvals are kept.")
    return chain(notice, [apply_note(conn)])


def update_person(conn, user_id: int, *, enabled: bool, include_shorts: bool, search_enabled: bool,
                  search_daily_limit: int) -> Notice:
    user = conn.execute(
        "SELECT id, username, display_name, youtube_stage FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise not_found("youtube.person.not_found", "That person no longer exists.")
    if not 0 <= search_daily_limit <= MAX_SEARCH_DAILY_LIMIT:
        raise ServiceError("youtube.search_limit.out_of_range", "Must be between {min} and {max}.",
                           params={"min": 0, "max": MAX_SEARCH_DAILY_LIMIT}, field="search_daily_limit")
    if not integration_registry.enabled(conn, integration_registry.YOUTUBE):
        raise ServiceError("youtube.disabled", "Turn on YouTube integration first.", status=409)
    with db.transaction(conn):
        conn.execute(
            "UPDATE users SET youtube_stage = ?, yt_include_shorts = ?, yt_search_enabled = ?, "
            "yt_search_daily_limit = ? WHERE id = ?",
            (yt_policy.STAGE_CURATED if enabled else None, int(include_shorts), int(search_enabled),
             search_daily_limit, user_id),
        )
        yt_policy.sync_embed_domain(conn)
        if (yt_policy.normalize_stage(user["youtube_stage"]) is not None) != enabled:
            system_events.log_event(
                conn, "integrations", "info",
                f"YouTube integration switched {'on' if enabled else 'off'} for {user['username']} "
                f"by {admin_name(conn)}.",
            )
    return chain(
        Notice("youtube.person.saved", "Saved YouTube settings for {name}.", {"name": user["display_name"]}),
        [apply_note(conn)],
    )


# ---- approvals ----

def _apply_access(conn, kind: str, target_id: str, access: AccessSelection) -> None:
    """Replace a channel's or video's approval scope (inside a transaction):
    what the "Who" editor does. Approving goes through _grant_access.
    Only the people it newly reaches are told (internal #224)."""
    root, key, users_t, groups_t, devices_t = yt_policy.SCOPE.tables(kind)
    before = youtube_audience.people_with(conn, kind, target_id)

    conn.execute(
        f"UPDATE {root} SET everyone = ?, approved_at = COALESCE(approved_at, ?) WHERE {key} = ?",
        (int(access.is_global), db.now_iso(), target_id),
    )
    for table, column, ids, parent in ((users_t, "user_id", access.user_ids, "users"),
                                       (groups_t, "group_id", access.group_ids, "groups"),
                                       (devices_t, "device_id", access.device_ids, "devices")):
        conn.execute(f"DELETE FROM {table} WHERE {key} = ?", (target_id,))
        valid = {r[0] for r in conn.execute(f"SELECT id FROM {parent}")} & set(ids)
        conn.executemany(f"INSERT INTO {table} ({key}, {column}) VALUES (?, ?)",
                         [(target_id, i) for i in sorted(valid)])

    newly = youtube_audience.people_with(conn, kind, target_id) - before

    if newly:
        # Live access is about a channel: its title and picture are there.
        item_table = "yt_channels" if kind == "live" else root
        item = conn.execute(f"SELECT title, thumbnail_url FROM {item_table} WHERE {key} = ?",
                            (target_id,)).fetchone()
        IntegrationNews.record(conn, integration_registry.YOUTUBE, newly, kind, target_id, item["title"],
                               item["thumbnail_url"])


def _grant_access(conn, kind: str, target_id: str, access: AccessSelection) -> list[Notice]:
    """Approve a channel or video for `access` without taking it away from
    anyone who already has it (internal #168). Returns what to tell the admin
    about the people who had it before."""
    existing = _access_map(conn, kind).get(target_id)

    if existing is None:
        _apply_access(conn, kind, target_id, access)
        return []

    merged = existing.merged_with(access)
    _apply_access(conn, kind, target_id, merged)

    if existing.is_global:
        return [Notice("youtube.approval.still_everyone", " It was already approved for everyone, and still is.")]

    if merged != access:
        return [Notice("youtube.approval.kept", " Everyone who already had it approved keeps it.")]

    return []


def _request_sync(conn) -> None:
    db.set_setting(conn, yt_policy.SYNC_RUN_NOW_SETTING, db.now_iso())


def add_channel(
    conn, text: str, access: AccessSelection, content: str | None = None, live: bool | None = None,
) -> Notice:
    """`content` (a CHANNEL_CONTENT key) and `live` (its live streams, GH
    #171) set what the channel covers in the same write as the approval;
    None leaves either as it is."""
    if content is not None and content not in CHANNEL_CONTENT:
        raise ServiceError("youtube.channel.bad_content", "Choose videos, Shorts or both.", field="content")

    ref = yt_urls.parse_channel_input(text)
    if ref is None:
        raise ServiceError("youtube.channel.bad_input", "Paste a channel link, an @handle or a channel ID.",
                           field="channel")
    _require_scope(access)
    try:
        info = yt_api.get_channel(conn, channel_id=ref.channel_id, handle=ref.handle, purpose="approval")
    except yt_api.YouTubeApiError as exc:
        raise _lookup_error(exc) from None
    if info is None:
        raise ServiceError("youtube.channel.not_found", "YouTube has no channel at that address.", field="channel")
    _refuse_blocked(conn, None, info["channel_id"], info["title"])
    with db.transaction(conn):
        conn.execute(
            "INSERT INTO yt_channels (channel_id, title, handle, thumbnail_url, uploads_playlist_id, approved_at, "
            "banner_url) VALUES (:channel_id, :title, :handle, :thumbnail_url, :uploads_playlist_id, :now, "
            ":banner_url) ON CONFLICT(channel_id) DO UPDATE SET title = excluded.title, handle = excluded.handle, "
            "thumbnail_url = excluded.thumbnail_url, uploads_playlist_id = excluded.uploads_playlist_id, "
            "banner_url = COALESCE(excluded.banner_url, yt_channels.banner_url)",
            {"banner_url": None, **info, "now": db.now_iso()},
        )

        if content is not None:
            videos, shorts = CHANNEL_CONTENT[content]
            conn.execute("UPDATE yt_channels SET include_videos = ?, include_shorts = ? WHERE channel_id = ?",
                         (videos, shorts, info["channel_id"]))

        kept = _grant_access(conn, "channel", info["channel_id"], access)

        # Live streams on at approval: for the same people (internal #310).
        if live:
            _grant_live(conn, info["channel_id"], access)
        elif live is False:
            _write_live(conn, info["channel_id"], AccessSelection(False))
    _request_sync(conn)
    return chain(
        Notice("youtube.channel.approved",
               "Approved {title}. Its videos appear on the Watch page after the next sync, within a few minutes.",
               {"title": info["title"]}),
        kept,
    )


def _existing(conn, kind: str, target_id: str) -> sqlite3.Row:
    root, key, *_ = yt_policy.SCOPE.tables(kind)
    row = conn.execute(f"SELECT * FROM {root} WHERE {key} = ?", (target_id,)).fetchone()
    if row is None:
        # Two literal codes, not an f-string: tests/test_i18n_server_codes.py
        # only sees string constants.
        if kind == "channel":
            raise not_found("youtube.channel.gone", "That's no longer approved.")
        raise not_found("youtube.video.gone", "That's no longer approved.")
    return row


def set_channel_access(conn, channel_id: str, access: AccessSelection) -> Notice:
    _require_scope(access)
    row = _existing(conn, "channel", channel_id)
    with db.transaction(conn):
        _apply_access(conn, "channel", channel_id, access)
    return Notice("youtube.access.saved", "Saved who {title} is approved for.", {"title": row["title"]})


CHANNEL_CONTENT = {"videos": (1, 0), "both": (1, 1), "shorts": (0, 1)}


def set_channel_content(conn, channel_id: str, content: str) -> Notice:
    """What an approved channel covers: its regular videos ("videos", the
    default), those and its Shorts ("both"), or its Shorts only
    ("shorts"). Shorts are shown only to people whose own Shorts option
    is on; the proxy checks the same things."""
    row = _existing(conn, "channel", channel_id)
    if content not in CHANNEL_CONTENT:
        raise ServiceError("youtube.channel.bad_content", "Choose videos, Shorts or both.", field="content")
    videos, shorts = CHANNEL_CONTENT[content]
    conn.execute("UPDATE yt_channels SET include_videos = ?, include_shorts = ? WHERE channel_id = ?",
                 (videos, shorts, channel_id))
    if content == "shorts":
        return Notice("youtube.channel.content_shorts",
                      "{title} now shows its Shorts only, to people who have Shorts included.",
                      {"title": row["title"]})
    if content == "both":
        return Notice("youtube.channel.content_both",
                      "{title} now shows its videos, and its Shorts to people who have Shorts included.",
                      {"title": row["title"]})
    return Notice("youtube.channel.content_videos", "{title} now shows its regular videos only.",
                  {"title": row["title"]})


# ---- live streams, per person (internal #171, #310) ----

def _write_live(conn, channel_id: str, access: AccessSelection) -> None:
    """Replace who this channel's live streams are on for (inside a
    transaction). Nobody = no row at all. yt_channels.include_live keeps
    saying whether they are on for anyone: the catalogue sync and the
    frequent live check read it to decide what to load."""
    if access.is_global or access.is_scoped:
        conn.execute("INSERT OR IGNORE INTO yt_live_access (channel_id) VALUES (?)", (channel_id,))
        _apply_access(conn, "live", channel_id, access)
    else:
        conn.execute("DELETE FROM yt_live_access WHERE channel_id = ?", (channel_id,))

    on = conn.execute("SELECT 1 FROM yt_live_access WHERE channel_id = ?", (channel_id,)).fetchone() is not None
    conn.execute("UPDATE yt_channels SET include_live = ? WHERE channel_id = ?", (int(on), channel_id))

    if on:
        _request_sync(conn)


def _grant_live(conn, channel_id: str, access: AccessSelection) -> None:
    """Turn live streams on for `access` without taking them from anyone."""
    existing = _access_map(conn, "live").get(channel_id)
    _write_live(conn, channel_id, existing.merged_with(access) if existing is not None else access)


def live_access(conn, channel_id: str) -> AccessSelection:
    return _access_map(conn, "live").get(channel_id, AccessSelection(False))


def set_channel_live(conn, channel_id: str, access: AccessSelection) -> Notice:
    """Who this channel's live streams are on for: live now, upcoming, and
    recordings of past streams. They play only for people who also have
    the channel; the proxy checks the same thing."""
    row = _existing(conn, "channel", channel_id)

    with db.transaction(conn):
        _write_live(conn, channel_id, access)

    if access.is_global or access.is_scoped:
        return Notice("youtube.channel.live_on",
                      "Saved who live streams from {title} are on for. New streams appear on the Watch page "
                      "after the next sync, within a few minutes.", {"title": row["title"]})

    return Notice("youtube.channel.live_off", "Live streams from {title} are off.", {"title": row["title"]})


def person_live(conn, user_id: int) -> list[dict] | None:
    """For a person's page: each channel they have, and whether its live
    streams are on for them and why ("person", "everyone", "device"; None
    = off). None when YouTube isn't on for them: off means off (#172)."""
    if user_id not in integration_registry.people_switched_on(conn, integration_registry.YOUTUBE):
        return None

    mine = ("{t}_users WHERE user_id = :u UNION SELECT x.channel_id FROM {t}_devices x "
            "JOIN devices d ON d.id = x.device_id WHERE d.user_id = :u AND d.ignored = 0")
    channels = conn.execute(
        "SELECT c.channel_id, c.title, l.everyone AS live_everyone FROM yt_channels c "
        "LEFT JOIN yt_live_access l ON l.channel_id = c.channel_id "
        "WHERE c.everyone = 1 OR c.channel_id IN (SELECT channel_id FROM " + mine.format(t="yt_channel") + ") "
        "ORDER BY c.title COLLATE NOCASE", {"u": user_id},
    ).fetchall()
    by_name = {r[0] for r in conn.execute("SELECT channel_id FROM yt_live_users WHERE user_id = ?", (user_id,))}
    by_device = {r[0] for r in conn.execute(
        "SELECT x.channel_id FROM yt_live_devices x JOIN devices d ON d.id = x.device_id "
        "WHERE d.user_id = ? AND d.ignored = 0", (user_id,))}

    def why(c) -> str | None:
        if c["channel_id"] in by_name:
            return "person"
        if c["live_everyone"]:
            return "everyone"
        return "device" if c["channel_id"] in by_device else None

    return [{"channel_id": c["channel_id"], "title": c["title"], "live": why(c)} for c in channels]


def person_search(conn, user_id: int) -> dict | None:
    """For a person's page: whether they may search YouTube, and how often a
    day. None when YouTube isn't on for them."""
    if user_id not in integration_registry.people_switched_on(conn, integration_registry.YOUTUBE):
        return None

    person = conn.execute("SELECT yt_search_enabled, yt_search_daily_limit FROM users WHERE id = ?",
                          (user_id,)).fetchone()
    return {"on": bool(person["yt_search_enabled"]), "daily_limit": person["yt_search_daily_limit"]}


def set_person_live(conn, user_id: int, channel_id: str, on: bool) -> Notice:
    """From a person's page: turn one channel's live streams on or off for
    this person by name. Live that reaches them as everyone, through a
    group or through a device is changed on the YouTube page."""
    row = _existing(conn, "channel", channel_id)
    user = conn.execute("SELECT display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise not_found("youtube.person.not_found", "That person no longer exists.")

    current = live_access(conn, channel_id)
    users = current.user_ids | {user_id} if on else current.user_ids - {user_id}

    with db.transaction(conn):
        _write_live(conn, channel_id, AccessSelection(current.is_global, frozenset(users), current.group_ids,
                                                      current.device_ids))

    if on:
        return Notice("youtube.person.live_on", "Live streams from {title} are on for {name}.",
                      {"title": row["title"], "name": user["display_name"]})
    return Notice("youtube.person.live_off", "Live streams from {title} are off for {name}.",
                  {"title": row["title"], "name": user["display_name"]})


def remove_channel(conn, channel_id: str) -> Notice:
    row = _existing(conn, "channel", channel_id)
    conn.execute("DELETE FROM yt_channels WHERE channel_id = ?", (channel_id,))
    return Notice("youtube.channel.removed", "Removed {title}. Its videos stop playing right away.",
                  {"title": row["title"]})


def add_video(conn, text: str, access: AccessSelection) -> Notice:
    video_id = yt_urls.parse_video_input(text)
    if video_id is None:
        raise ServiceError("youtube.video.bad_input", "Paste a video link or a video ID.", field="video")
    _require_scope(access)
    try:
        rows = yt_api.get_videos(conn, [video_id], purpose="approval")
        if rows and rows[0]["is_short"] is None:
            probed = yt_api.probe_is_short(video_id)
            rows[0]["is_short"] = None if probed is None else int(probed)
    except yt_api.YouTubeApiError as exc:
        raise _lookup_error(exc) from None
    if not rows:
        raise ServiceError("youtube.video.not_found", "YouTube has no video at that address.", field="video")
    row = rows[0]
    _refuse_blocked(conn, video_id, row["channel_id"], row["title"])
    with db.transaction(conn):
        yt_api.upsert_video(conn, row)
        kept = _grant_access(conn, "video", video_id, access)
    notice = Notice("youtube.video.approved", "Approved {title}.", {"title": row["title"]})
    if not row["embeddable"]:
        kept.append(Notice("youtube.video.not_embeddable",
                           " Its owner doesn't allow it to play outside YouTube, so it won't play on "
                           "the Watch page.", level="warning"))
    return chain(notice, kept)


def set_video_access(conn, video_id: str, access: AccessSelection) -> Notice:
    _require_scope(access)
    row = _existing(conn, "video", video_id)
    with db.transaction(conn):
        _apply_access(conn, "video", video_id, access)
    return Notice("youtube.access.saved", "Saved who {title} is approved for.", {"title": row["title"]})


def remove_video(conn, video_id: str) -> Notice:
    row = _existing(conn, "video", video_id)
    with db.transaction(conn):
        _apply_access(conn, "video", video_id, AccessSelection(False))
        conn.execute("UPDATE yt_videos SET approved_at = NULL WHERE video_id = ?", (video_id,))
    return Notice("youtube.video.removed", "Removed {title}.", {"title": row["title"]})


def remove_approvals(conn, *, channel_ids: list[str], video_ids: list[str], everything: bool) -> Notice:
    """Remove several approvals at once, or all of them. Approved channels
    are deleted (their cached videos stay until pruned); directly approved
    videos lose their approval, like remove_video()."""
    with db.transaction(conn):
        if everything:
            channel_ids = [r[0] for r in conn.execute("SELECT channel_id FROM yt_channels")]
            video_ids = [r[0] for r in conn.execute(
                f"SELECT video_id FROM yt_videos WHERE everyone = 1 OR video_id IN ({_DIRECT_VIDEOS})")]
        channels = 0
        for channel_id in dict.fromkeys(channel_ids):
            channels += conn.execute("DELETE FROM yt_channels WHERE channel_id = ?", (channel_id,)).rowcount
        videos = 0
        for video_id in dict.fromkeys(video_ids):
            if conn.execute("SELECT 1 FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone() is None:
                continue
            _apply_access(conn, "video", video_id, AccessSelection(False))
            conn.execute("UPDATE yt_videos SET approved_at = NULL WHERE video_id = ?", (video_id,))
            videos += 1
    if not channels and not videos:
        raise ServiceError("youtube.approvals.none_selected", "Nothing was selected to remove.")
    return Notice("youtube.approvals.removed",
                  "Removed {channels} channel(s) and {videos} video(s). They stop playing right away.",
                  {"channels": channels, "videos": videos})


# ---- the block list ----

def _refuse_blocked(conn, video_id: str | None, channel_id: str | None, title: str) -> None:
    """Approving never overrides the block list: unblock first."""
    if yt_policy.blocked_by_parent(conn, video_id, channel_id):
        raise ServiceError("youtube.blocked.unblock_first",
                           "{title} is on the block list (the video or its channel). Unblock it first.",
                           params={"title": title}, status=409)


def _unapprove_video(conn, video_id: str) -> None:
    _apply_access(conn, "video", video_id, AccessSelection(False))
    conn.execute("UPDATE yt_videos SET approved_at = NULL WHERE video_id = ?", (video_id,))


def _known_channel(conn, channel_id: str) -> dict | None:
    """A channel's title from OptiGate's own tables (no YouTube lookup)."""
    row = conn.execute(
        "SELECT title FROM yt_channels WHERE channel_id = :c "
        "UNION ALL SELECT channel_title FROM yt_search_items WHERE channel_id = :c AND channel_title IS NOT NULL "
        "UNION ALL SELECT channel_title FROM yt_videos WHERE channel_id = :c AND channel_title IS NOT NULL "
        "UNION ALL SELECT channel_title FROM yt_requests WHERE channel_id = :c AND channel_title IS NOT NULL "
        "LIMIT 1", {"c": channel_id},
    ).fetchone()
    return None if row is None else {"channel_id": channel_id, "title": row[0]}


def _known_video(conn, video_id: str) -> dict | None:
    row = conn.execute(
        "SELECT title, channel_id, channel_title FROM yt_videos WHERE video_id = :v "
        "UNION ALL SELECT title, channel_id, channel_title FROM yt_search_items WHERE video_id = :v LIMIT 1",
        {"v": video_id},
    ).fetchone()
    return None if row is None else dict(row)


def block(conn, kind: str, text: str) -> Notice:
    """Put a channel or a video on the household block list. From then on
    nobody can play it, ask for it or have it approved, and it never shows
    in a search; existing approvals of it are removed and requests still
    waiting for it are declined. Blocking a channel covers all its videos,
    including ones approved one by one.

    The name comes from OptiGate's own tables when it has seen the item,
    else from one YouTube lookup. A well-formed ID is blocked even when
    YouTube can't be reached (listed under its ID): blocking must not
    depend on the API being up."""
    if kind == "channel":
        ref = yt_urls.parse_channel_input(text)
        if ref is None:
            raise ServiceError("youtube.channel.bad_input", "Paste a channel link, an @handle or a channel ID.",
                               field="target")
        info = _known_channel(conn, ref.channel_id) if ref.channel_id else None
        if info is None:
            try:
                info = yt_api.get_channel(conn, channel_id=ref.channel_id, handle=ref.handle, purpose="approval")
            except yt_api.YouTubeApiError as exc:
                if not ref.channel_id:
                    raise _lookup_error(exc) from None
            if info is None:
                if not ref.channel_id:
                    raise ServiceError("youtube.channel.not_found", "YouTube has no channel at that address.",
                                       field="target")
                info = {"channel_id": ref.channel_id, "title": ref.channel_id}
        target_id, title, channel_id, channel_title = info["channel_id"], info["title"], info["channel_id"], None
    else:
        video_id = yt_urls.parse_video_input(text)
        if video_id is None:
            raise ServiceError("youtube.video.bad_input", "Paste a video link or a video ID.", field="target")
        info = _known_video(conn, video_id)
        if info is None:
            try:
                rows = yt_api.get_videos(conn, [video_id], purpose="approval")
            except yt_api.YouTubeApiError:
                rows = []
            info = rows[0] if rows else {"title": video_id, "channel_id": None, "channel_title": None}
        target_id, title = video_id, info["title"]
        channel_id, channel_title = info["channel_id"], info["channel_title"]
    now = db.now_iso()
    with db.transaction(conn):
        yt_policy.BLOCKED.add(conn, kind, target_id, title, channel_id, channel_title, now)
        if kind == "channel":
            conn.execute("DELETE FROM yt_channels WHERE channel_id = ?", (target_id,))
            for row in conn.execute(
                f"SELECT video_id FROM yt_videos WHERE channel_id = ? AND (everyone = 1 OR video_id IN "
                f"({_DIRECT_VIDEOS}))", (target_id,),
            ).fetchall():
                _unapprove_video(conn, row["video_id"])
        else:
            if conn.execute("SELECT 1 FROM yt_videos WHERE video_id = ?", (target_id,)).fetchone() is not None:
                _unapprove_video(conn, target_id)
        curated_requests.decline_for_block(conn, REQUESTS, kind, target_id, now)
    if kind == "channel":
        return Notice("youtube.blocked.channel_added",
                      "Blocked {title}. Nothing from this channel can be played, searched for or asked for.",
                      {"title": title})
    return Notice("youtube.blocked.video_added",
                  "Blocked {title}. It can't be played, searched for or asked for.", {"title": title})


def unblock(conn, kind: str, target_id: str) -> Notice:
    title = yt_policy.BLOCKED.title(conn, kind, target_id)
    if title is None:
        raise not_found("youtube.blocked.not_found", "That's no longer on the block list.")
    yt_policy.BLOCKED.remove(conn, kind, target_id)
    return Notice("youtube.blocked.removed",
                  "Unblocked {title}. It isn't approved for anyone; approve it if it should play.",
                  {"title": title})


def add_search_bonus(conn, user_id: int, extra: int) -> Notice:
    """Give a person more live YouTube searches for today only, on top of
    their daily number. Several grants in one day add up; it lapses at the
    quota day's end (midnight Pacific). The household's own daily search
    allowance still applies."""
    user = conn.execute(
        "SELECT id, display_name, yt_search_bonus, yt_search_bonus_day FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if user is None:
        raise not_found("youtube.person.not_found", "That person no longer exists.")
    if not 1 <= extra <= MAX_SEARCH_DAILY_LIMIT:
        raise ServiceError("youtube.search_bonus.out_of_range", "Must be between {min} and {max}.",
                           params={"min": 1, "max": MAX_SEARCH_DAILY_LIMIT}, field="extra")
    today = yt_api.quota_day()
    already = max(0, user["yt_search_bonus"] or 0) if user["yt_search_bonus_day"] == today else 0
    total = min(MAX_SEARCH_DAILY_LIMIT, already + extra)
    conn.execute("UPDATE users SET yt_search_bonus = ?, yt_search_bonus_day = ? WHERE id = ?",
                 (total, today, user_id))
    return Notice("youtube.search_bonus.added",
                  "{name} has {extra} more YouTube searches today ({total} extra in all). It ends when the day resets.",
                  {"name": user["display_name"], "extra": total - already, "total": total})


def keep_unwatched(conn, kind: str, target_id: str) -> Notice:
    return youtube_audience.keep(conn, kind, target_id)


# ---- requests ----

def decide_request(conn, request_id: int, action: str, *, note: str = "",
                   access: AccessSelection | None = None, content: str | None = None) -> Notice:
    request = curated_requests.open_request(conn, REQUESTS, request_id)
    if action == "decline":
        curated_requests.answer(conn, REQUESTS, request_id, "declined", note)
        return Notice("youtube.request.declined", "Declined {title}.", {"title": request["title"]})
    scope = access if access is not None else curated_requests.requester_scope(request)
    if action == "approve_channel":
        channel_id = request["target_id"] if request["kind"] == "channel" else request["channel_id"]
        if not yt_policy.is_channel_id(channel_id):
            raise ServiceError("youtube.request.no_channel", "This request has no channel to approve.")
        result = add_channel(conn, channel_id, scope, content)
        approved = ("channel", channel_id)
    elif action == "approve_video" and request["kind"] == "video":
        result = add_video(conn, request["target_id"], scope)
        approved = ("video", request["target_id"])
    elif action == "approve_live" and (request["kind"] == "live" or request["live_state"] is not None):
        # The channel's live streams, for the asker unless the parent
        # chose otherwise (internal #310). A stream's own request can be
        # answered this way too.
        channel_id = request["target_id"] if request["kind"] == "live" else request["channel_id"]
        result = set_channel_live(conn, channel_id, live_access(conn, channel_id).merged_with(scope))
        approved = ("live", channel_id)
    else:
        raise ServiceError("youtube.request.bad_action", "That isn't a way to answer this request.", field="action")
    curated_requests.answer(conn, REQUESTS, request_id, "approved", note)
    IntegrationNews.add_note(conn, integration_registry.YOUTUBE, request["user_id"], *approved, note)
    return result


def request_sync(conn) -> Notice:
    if not yt_api.is_configured(conn):
        raise ServiceError("youtube.api_key.missing", "Add the Google key first.", status=409)
    _request_sync(conn)
    return Notice("youtube.sync.requested", "OptiGate looks for new videos within about five minutes.")
