#!/usr/bin/env python3
"""YouTube Data API v3 client (the internal design notes, "YouTube
search and API quota").

Every request goes through call(), which:
  - refuses without an API key (NotConfigured) and, once Google has said
    the day's quota is used up, until the Pacific-time reset
    (QuotaExceeded) -- without touching the network;
  - sends the key in the X-goog-api-key header, never in the URL, so it
    can't leak into a log line or an exception message;
  - writes one yt_api_calls row per request (method, units, purpose, who
    for searches, outcome) -- the usage card and the quota guard read it;
  - records whether Google took the key (KEY_CHECK), for the Setup tab.

Playing a video costs no quota at all: the embedded player uses YouTube's
own internal API with no key of ours. Only OptiGate's server-side calls
(sync, approvals, play-time lookups of uncached videos, searches) do.

Callers fail closed on any YouTubeApiError.
"""
from __future__ import annotations

import html
import http.client
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from typing import Any, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import db
import system_events
from credential_check import CredentialCheck
from curated_tables import ApiCallLog
from http_errors import error_body
import stored_secrets
import yt_policy

API_BASE = "https://www.googleapis.com/youtube/v3/"
SHORTS_URL = "https://www.youtube.com/shorts/{video_id}"
# Cost per request (Data API v3 quota costs). search.list is counted on
# its own daily allowance (SEARCH_METHOD, one per call); the other methods
# share the daily units.
COSTS = {"search": 1, "videos": 1, "channels": 1, "playlistItems": 1}
SEARCH_METHOD = "search"
PURPOSES = frozenset({"search", "approval", "sync", "resolve"})
CALLS = ApiCallLog("yt_api_calls")
BATCH = 50  # ids per videos.list call / items per playlistItems page
DEFAULT_TIMEOUT = 5.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ERROR_BYTES = 4000
USER_AGENT = "OptiGate"
# A browser-like agent for the /shorts/ probe, which is a web page, not the API.
BROWSER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_QUOTA_REASONS = frozenset({"quotaExceeded", "dailyLimitExceeded"})
_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")
_PACIFIC_STANDARD = timezone(timedelta(hours=-8))

QUOTA_EXHAUSTED_MESSAGE = (
    "The YouTube API quota for today is used up. Approved videos keep playing and searches use "
    "saved results; approving new channels or videos works again after midnight Pacific time."
)
SEARCH_EXHAUSTED_MESSAGE = (
    "Today's YouTube searches are used up. Approved videos keep playing and searches use saved "
    "results until midnight Pacific time; approving and syncing are not affected."
)


class YouTubeApiError(RuntimeError):
    """A Data API request couldn't be completed. Callers must fail closed."""


class NotConfigured(YouTubeApiError):
    """No API key is set (Integrations > YouTube)."""


class QuotaExceeded(YouTubeApiError):
    """Google refused for quota; nothing more is sent until the reset."""


class ApiHttpError(YouTubeApiError):
    def __init__(self, status: int, reason: str | None) -> None:
        super().__init__(f"YouTube API answered HTTP {status} ({reason or 'no reason given'})")
        self.status = status
        self.reason = reason


def _counts_against_key(exc: Exception) -> bool:
    """Google knows a key it answers "quota used up" or "not found" to."""
    if isinstance(exc, ApiHttpError):
        return exc.status != HTTPStatus.NOT_FOUND
    return isinstance(exc, YouTubeApiError) and not isinstance(exc, QuotaExceeded)


KEY_CHECK = CredentialCheck(yt_policy.KEY_CHECK_SETTING, counts=_counts_against_key)

# Bypass environment proxy variables, like cr_api.py: the proxy helper must
# never call back through the Squid instance waiting for its verdict.
_OPENER = build_opener(ProxyHandler({}))


class _NoRedirect(HTTPRedirectHandler):
    """The /shorts/ probe needs to SEE the redirect, not follow it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (urllib's signature)
        return None


_PROBE_OPENER = build_opener(ProxyHandler({}), _NoRedirect())


# ---- the quota day ----

def _pacific(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return now.astimezone(ZoneInfo("America/Los_Angeles"))
    except Exception:  # no tz database in this image: standard time is close enough
        return now.astimezone(_PACIFIC_STANDARD)


def quota_day(now: datetime | None = None) -> str:
    """The Pacific-time date the Data API quota counts against."""
    return _pacific(now).date().isoformat()


def next_reset(now: datetime | None = None) -> datetime:
    """The next quota reset (midnight Pacific), in UTC."""
    local = _pacific(now)
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(timezone.utc)


def api_key(conn: sqlite3.Connection) -> str:
    """Stored encrypted (common/stored_secrets.py, internal #176)."""
    return stored_secrets.get_secret(conn, yt_policy.API_KEY_SETTING).strip()


def is_configured(conn: sqlite3.Connection) -> bool:
    return bool(api_key(conn))


def daily_limit(conn: sqlite3.Connection) -> int:
    return yt_policy.int_setting(conn, yt_policy.QUOTA_LIMIT_SETTING)


def search_limit(conn: sqlite3.Connection) -> int:
    return yt_policy.int_setting(conn, yt_policy.SEARCH_QUOTA_SETTING)


def units_used(conn: sqlite3.Connection, day: str | None = None) -> int:
    """Units spent today by everything except searches."""
    return CALLS.units(conn, day or quota_day(), SEARCH_METHOD, only=False)


def searches_used(conn: sqlite3.Connection, day: str | None = None) -> int:
    """Searches counted against today's search allowance."""
    return CALLS.units(conn, day or quota_day(), SEARCH_METHOD, only=True)


def is_exhausted(conn: sqlite3.Connection) -> bool:
    """Google refused a non-search request for quota today."""
    return db.get_setting(conn, yt_policy.QUOTA_EXHAUSTED_SETTING) == quota_day()


def is_search_exhausted(conn: sqlite3.Connection) -> bool:
    """Today's search allowance is spent: by OptiGate's own count, or
    because Google refused a search for quota."""
    if db.get_setting(conn, yt_policy.SEARCH_EXHAUSTED_SETTING) == quota_day():
        return True
    return searches_used(conn) >= search_limit(conn)


def mark_exhausted(conn: sqlite3.Connection, *, search: bool = False) -> None:
    """Record that Google refused for quota today -- the search allowance
    or the shared units, whichever the refused request draws on -- and log
    it on the Events page once per day."""
    day = quota_day()
    key = yt_policy.SEARCH_EXHAUSTED_SETTING if search else yt_policy.QUOTA_EXHAUSTED_SETTING
    if db.get_setting(conn, key) == day:
        return
    db.set_setting(conn, key, day)
    system_events.log_event(
        conn, "yt_quota", "error", SEARCH_EXHAUSTED_MESSAGE if search else QUOTA_EXHAUSTED_MESSAGE
    )


# ---- one request ----

def _record(
    conn: sqlite3.Connection, method: str, units: int, purpose: str, outcome: str,
    user_id: int | None, device_id: int | None, detail: str | None,
) -> None:
    CALLS.record(conn, quota_day(), method, units, purpose, outcome, user_id, device_id, detail)


def _error_reason(body: str) -> str | None:
    try:
        error = json.loads(body).get("error") or {}
    except (ValueError, AttributeError):
        return None
    errors = error.get("errors") if isinstance(error, dict) else None
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return errors[0].get("reason")
    return error.get("status") if isinstance(error, dict) else None


def call(
    conn: sqlite3.Connection, method: str, params: dict[str, Any], *, purpose: str,
    user_id: int | None = None, device_id: int | None = None, timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """One Data API request: GET {API_BASE}{method}?{params}."""
    if method not in COSTS:
        raise ValueError(f"unknown YouTube API method {method!r}")
    if purpose not in PURPOSES:
        raise ValueError(f"unknown YouTube API purpose {purpose!r}")
    key = api_key(conn)
    if not key:
        raise NotConfigured("No YouTube API key is set.")
    is_search = method == SEARCH_METHOD
    if is_search and is_search_exhausted(conn):
        raise QuotaExceeded(SEARCH_EXHAUSTED_MESSAGE)
    if not is_search and is_exhausted(conn):
        raise QuotaExceeded(QUOTA_EXHAUSTED_MESSAGE)

    request = Request(
        API_BASE + method + "?" + urlencode(params, doseq=True),
        headers={"Accept": "application/json", "User-Agent": USER_AGENT, "X-goog-api-key": key},
    )
    with KEY_CHECK.request(conn, key):
        return _answer(conn, request, method, purpose, user_id, device_id, timeout)


def _answer(
    conn: sqlite3.Connection, request: Request, method: str, purpose: str,
    user_id: int | None, device_id: int | None, timeout: float,
) -> dict[str, Any]:
    is_search = method == SEARCH_METHOD
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE_BYTES)
    except HTTPError as exc:
        reason = _error_reason(error_body(exc, MAX_ERROR_BYTES).decode("utf-8", errors="replace"))
        if exc.code == 403 and reason in _QUOTA_REASONS:
            _record(conn, method, 0, purpose, "quota_exceeded", user_id, device_id, reason)
            mark_exhausted(conn, search=is_search)
            raise QuotaExceeded(SEARCH_EXHAUSTED_MESSAGE if is_search else QUOTA_EXHAUSTED_MESSAGE) from None
        _record(conn, method, COSTS[method], purpose, f"http_{exc.code}", user_id, device_id, reason)
        raise ApiHttpError(exc.code, reason) from None
    except (URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        _record(conn, method, 0, purpose, "network_error", user_id, device_id, type(exc).__name__)
        raise YouTubeApiError(f"could not reach the YouTube API ({type(exc).__name__})") from None

    _record(conn, method, COSTS[method], purpose, "ok", user_id, device_id, None)
    try:
        decoded = json.loads(body)
    except ValueError:
        raise YouTubeApiError("the YouTube API sent malformed JSON") from None
    if not isinstance(decoded, dict):
        raise YouTubeApiError("the YouTube API sent an unexpected answer")
    return decoded


# ---- parsing helpers ----

def parse_duration(text: str | None) -> int | None:
    """ISO 8601 duration (PT4M13S, P1DT2H) in seconds, or None."""
    match = _DURATION.fullmatch(text or "")
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def _thumbnail(snippet: dict[str, Any]) -> str | None:
    thumbs = snippet.get("thumbnails") or {}
    for size in ("medium", "high", "default"):
        url = (thumbs.get(size) or {}).get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return None


MAX_DESCRIPTION = 5000  # YouTube's own limit


def _description(snippet: dict[str, Any]) -> str:
    text = snippet.get("description")
    return text[:MAX_DESCRIPTION] if isinstance(text, str) else ""


_LIVE_STATES = ("live", "upcoming")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T[0-9:.]{5,15}Z")


def _live(item: dict[str, Any]) -> tuple[str | None, str | None]:
    """(live_state, live_starts_at) of a videos.list item (internal #171). A
    video that ever was a broadcast keeps liveStreamingDetails, so one
    that is neither live nor upcoming is the recording of a past stream."""
    details = item.get("liveStreamingDetails")
    if not isinstance(details, dict):
        return None, None

    state = (item.get("snippet") or {}).get("liveBroadcastContent")
    starts = details.get("actualStartTime") or details.get("scheduledStartTime")
    starts = starts if isinstance(starts, str) and _TIMESTAMP.fullmatch(starts) else None

    return (state if state in _LIVE_STATES else "ended"), starts


def video_row(item: dict[str, Any]) -> dict[str, Any] | None:
    """A videos.list item as yt_videos columns (approval columns excluded).
    is_short is 0 for a live stream and for anything longer than a Short
    can be, else None (unknown until probed)."""
    video_id = item.get("id")
    snippet = item.get("snippet") or {}
    if not yt_policy.is_video_id(video_id) or not yt_policy.is_channel_id(snippet.get("channelId")):
        return None
    duration = parse_duration((item.get("contentDetails") or {}).get("duration"))
    status = item.get("status") or {}
    live_state, live_starts_at = _live(item)
    longer_than_a_short = duration is not None and duration > yt_policy.SHORTS_MAX_SECONDS
    return {
        "video_id": video_id,
        "channel_id": snippet["channelId"],
        "channel_title": snippet.get("channelTitle"),
        "title": snippet.get("title") or video_id,
        "thumbnail_url": _thumbnail(snippet),
        "published_at": snippet.get("publishedAt"),
        "duration_seconds": duration,
        "embeddable": 0 if status.get("embeddable") is False else 1,
        "made_for_kids": None if status.get("madeForKids") is None else int(bool(status["madeForKids"])),
        "is_short": 0 if live_state is not None or longer_than_a_short else None,
        "last_synced_at": db.now_iso(),
        "description": _description(snippet),
        "live_state": live_state,
        "live_starts_at": live_starts_at,
    }


def upsert_video(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    """Insert or refresh a yt_videos row. Never touches the approval
    columns (everyone, approved_at); keeps a known is_short, and a known
    description, when the new value is unknown. A stream already stored
    stays one: once it is no longer live or upcoming it is 'ended'. A
    stored ordinary upload only becomes a stream when it goes live, so a
    premiere in the uploads playlists isn't taken for one (internal #171)."""
    row = {"description": None, "live_state": None, "live_starts_at": None, **row}
    conn.execute(
        "INSERT INTO yt_videos (video_id, channel_id, channel_title, title, thumbnail_url, published_at, "
        "duration_seconds, embeddable, made_for_kids, is_short, last_synced_at, description, live_state, "
        "live_starts_at) "
        "VALUES (:video_id, :channel_id, :channel_title, :title, :thumbnail_url, :published_at, "
        ":duration_seconds, :embeddable, :made_for_kids, :is_short, :last_synced_at, :description, "
        ":live_state, :live_starts_at) "
        "ON CONFLICT(video_id) DO UPDATE SET channel_id = excluded.channel_id, "
        "channel_title = excluded.channel_title, title = excluded.title, "
        "thumbnail_url = excluded.thumbnail_url, published_at = excluded.published_at, "
        "duration_seconds = excluded.duration_seconds, embeddable = excluded.embeddable, "
        "made_for_kids = excluded.made_for_kids, "
        "is_short = COALESCE(excluded.is_short, yt_videos.is_short), "
        "description = COALESCE(excluded.description, yt_videos.description), "
        "live_state = CASE WHEN excluded.live_state IN ('live', 'upcoming') THEN excluded.live_state "
        "WHEN yt_videos.live_state IS NOT NULL THEN 'ended' END, "
        "live_starts_at = COALESCE(excluded.live_starts_at, yt_videos.live_starts_at), "
        "last_synced_at = excluded.last_synced_at",
        row,
    )


# Where the Watch page loads channel pictures from: the one image host it
# (and the network rules) already allow for channel icons.
BANNER_HOST = "yt3.ggpht.com"
_BANNER_SOURCES = ("https://yt3.googleusercontent.com/", "https://yt3.ggpht.com/")
_BANNER_PATH = re.compile(r"[A-Za-z0-9_\-]{10,300}")


def _banner(item: dict[str, Any]) -> str:
    """A channels.list item's banner as a URL on BANNER_HOST, or '' when
    it has none. YouTube names yt3.googleusercontent.com; yt3.ggpht.com
    serves the same picture. Anything that isn't that exact shape is
    dropped, so the page never loads an image from anywhere else."""
    url = (((item.get("brandingSettings") or {}).get("image") or {}).get("bannerExternalUrl"))
    if not isinstance(url, str):
        return ""
    for prefix in _BANNER_SOURCES:
        if url.startswith(prefix) and _BANNER_PATH.fullmatch(url[len(prefix):]):
            return f"https://{BANNER_HOST}/{url[len(prefix):]}"
    return ""


def get_channel_banner(conn: sqlite3.Connection, channel_id: str, *, purpose: str = "resolve") -> str:
    """One channel's banner URL ('' when it has none); 1 unit."""
    items = call(conn, "channels", {"part": "brandingSettings", "id": channel_id, "maxResults": 1},
                 purpose=purpose).get("items") or []
    return _banner(items[0]) if items else ""


# ---- API operations ----

def get_channel(
    conn: sqlite3.Connection, *, channel_id: str | None = None, handle: str | None = None,
    purpose: str = "approval",
) -> dict[str, Any] | None:
    """One channel by id or @handle, or None when YouTube has no such channel."""
    params: dict[str, Any] = {"part": "snippet,contentDetails,brandingSettings", "maxResults": 1}
    if channel_id:
        params["id"] = channel_id
    elif handle:
        params["forHandle"] = handle
    else:
        raise ValueError("get_channel() needs a channel_id or a handle")
    items = call(conn, "channels", params, purpose=purpose).get("items") or []
    if not items or not yt_policy.is_channel_id(items[0].get("id")):
        return None
    item = items[0]
    snippet = item.get("snippet") or {}
    uploads = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    return {
        "channel_id": item["id"],
        "title": snippet.get("title") or item["id"],
        "handle": snippet.get("customUrl"),
        "thumbnail_url": _thumbnail(snippet),
        "uploads_playlist_id": uploads if isinstance(uploads, str) else None,
        "banner_url": _banner(item),
    }


def get_videos(conn: sqlite3.Connection, video_ids: Iterable[str], *, purpose: str) -> list[dict[str, Any]]:
    """videos.list for any number of ids, BATCH per request (1 unit each)."""
    ids = [v for v in dict.fromkeys(video_ids) if yt_policy.is_video_id(v)]
    rows: list[dict[str, Any]] = []
    for start in range(0, len(ids), BATCH):
        params = {
            "part": "snippet,contentDetails,status,liveStreamingDetails",
            "id": ",".join(ids[start:start + BATCH]),
            "maxResults": BATCH,
        }
        data = call(conn, "videos", params, purpose=purpose)
        rows.extend(row for row in (video_row(item) for item in data.get("items") or []) if row)
    return rows


def live_playlist_id(channel_id: str) -> str:
    """A channel's live streams playlist: UULV + the id after "UC" (as
    controller/yt_sync.py's LIVE kind reads it)."""
    return "UULV" + channel_id[2:]


def playlist_video_ids(
    conn: sqlite3.Connection, playlist_id: str, page_token: str | None = None, *, purpose: str = "sync",
) -> tuple[list[str], str | None]:
    """One page of a playlist's video ids, newest first, and the next
    page's token. A playlist YouTube doesn't have (a channel with no
    Shorts has no UUSH... playlist) is an empty page, not an error."""
    params: dict[str, Any] = {"part": "contentDetails", "playlistId": playlist_id, "maxResults": BATCH}
    if page_token:
        params["pageToken"] = page_token
    try:
        data = call(conn, "playlistItems", params, purpose=purpose)
    except ApiHttpError as exc:
        if exc.status == 404:
            return [], None
        raise
    ids = [
        (item.get("contentDetails") or {}).get("videoId") for item in data.get("items") or []
    ]
    token = data.get("nextPageToken")
    return [v for v in ids if yt_policy.is_video_id(v)], token if isinstance(token, str) else None


def search_videos(
    conn: sqlite3.Connection, query: str, *, user_id: int | None, device_id: int | None, max_results: int = 25,
) -> list[dict[str, Any]]:
    """A live YouTube search (one of the day's search allowance): embeddable videos only, strict
    SafeSearch. Titles come HTML-escaped from search.list; unescaped here."""
    data = call(
        conn, "search",
        {"part": "snippet", "type": "video", "q": query, "safeSearch": "strict",
         "videoEmbeddable": "true", "maxResults": max_results},
        purpose="search", user_id=user_id, device_id=device_id,
    )
    results = []
    for item in data.get("items") or []:
        video_id = (item.get("id") or {}).get("videoId")
        snippet = item.get("snippet") or {}
        if not yt_policy.is_video_id(video_id) or not yt_policy.is_channel_id(snippet.get("channelId")):
            continue
        results.append({
            "video_id": video_id,
            "title": html.unescape(snippet.get("title") or video_id),
            "channel_id": snippet["channelId"],
            "channel_title": html.unescape(snippet.get("channelTitle") or ""),
            "thumbnail_url": _thumbnail(snippet),
            "published_at": snippet.get("publishedAt"),
        })
    return results


def probe_is_short(video_id: str, timeout: float = 3.0) -> bool | None:
    """Whether YouTube serves this id as a Short: /shorts/<id> answers 200
    for a Short and redirects to /watch otherwise. No quota (it's a web
    page). None when it can't tell."""
    if not yt_policy.is_video_id(video_id):
        return None
    request = Request(SHORTS_URL.format(video_id=video_id), method="HEAD", headers={"User-Agent": BROWSER_AGENT})
    try:
        with _PROBE_OPENER.open(request, timeout=timeout) as response:
            return response.status == 200
    except HTTPError as exc:
        return False if 300 <= exc.code < 400 else None
    except (URLError, TimeoutError, OSError, http.client.HTTPException):
        return None


def resolve_videos(conn: sqlite3.Connection, video_ids: Iterable[str]) -> None:
    """Look up uncached videos (1 unit per BATCH, purpose 'resolve'),
    classify each as a Short if it could be one, and cache them. Raises
    YouTubeApiError."""
    for row in get_videos(conn, video_ids, purpose="resolve"):
        if row["is_short"] is None:
            probed = probe_is_short(row["video_id"])
            row["is_short"] = None if probed is None else int(probed)

        upsert_video(conn, row)


def resolve_video(conn: sqlite3.Connection, video_id: str) -> sqlite3.Row | None:
    """Look up one uncached video, cache it, and return its row (None
    when YouTube has no such video). The `resolver`
    yt_policy.decide_video() takes. Raises YouTubeApiError."""
    resolve_videos(conn, [video_id])
    return conn.execute("SELECT * FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()
