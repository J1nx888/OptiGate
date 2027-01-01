#!/usr/bin/env python3
"""Classify decrypted requests to YouTube's embedded-player host for
proxy/authz_helper.py, and parse the channel/video links an admin pastes.

No network I/O and no state, like common/cr_urls.py. The request classes
come from a real embedded playback captured on 2026-10-02 (design doc,
findings 8-10): everything the player loads lives on
www.youtube-nocookie.com under /embed/, /s/, /youtubei/v1/, /api/stats/,
/ptracking, /api/timedtext and /generate_204.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import parse_qs, urlsplit

import yt_policy


class YtRequestKind(Enum):
    EMBED_PAGE = "embed_page"    # /embed/<one video id>: the gated request
    EMBED_OTHER = "embed_other"  # any other /embed form (playlists, live_stream, ...)
    PLAYER_API = "player_api"    # /youtubei/v1/*: ids in the POST body (phase 2: ICAP)
    STATS = "stats"              # playback stats: the id IS in the URL
    STATIC = "static"            # the player's code, styles, pings
    OTHER = "other"


@dataclass(frozen=True)
class YtRequest:
    kind: YtRequestKind
    video_ids: tuple[str, ...] = ()


_EMBED_PATH = re.compile(r"/embed/([^/]+)/?")
# Query parameters that make an embed load OTHER videos than the one in
# its path -- an approved id plus ?playlist=<anything> would play anything.
FORBIDDEN_EMBED_PARAMS = frozenset({"playlist", "list", "listtype", "v"})
# Special embed paths that happen to be 11 characters long, like an id.
RESERVED_EMBED_NAMES = frozenset({"videoseries", "live_stream"})
# (path prefix, query parameter carrying the video id)
_STATS_PATHS = (("/api/stats/", "docid"), ("/ptracking", "video_id"), ("/api/timedtext", "v"))
# A real stats ping names one video. Each id costs a cache lookup in the
# proxy's check, so a crafted ping can't make it do thousands (internal #463).
MOST_STATS_IDS = 10
_STATIC_PREFIXES = ("/s/", "/yts/")
_STATIC_PATHS = frozenset({"/generate_204", "/error_204", "/favicon.ico", "/robots.txt"})


def classify(path: str) -> YtRequest:
    """`path`: the decrypted request's path and query as YouTube is sent
    them, not decoded: a decoded "#" would hide what follows (internal #823)."""
    route, _, raw_query = (path or "/").partition("?")
    query = parse_qs(raw_query, keep_blank_values=True)

    embed = _EMBED_PATH.fullmatch(route)
    if embed:
        video_id = embed.group(1)
        if (yt_policy.is_video_id(video_id) and video_id not in RESERVED_EMBED_NAMES
                and not FORBIDDEN_EMBED_PARAMS & set(query)):
            return YtRequest(YtRequestKind.EMBED_PAGE, (video_id,))
        return YtRequest(YtRequestKind.EMBED_OTHER)
    if route == "/embed" or route.startswith("/embed/"):
        return YtRequest(YtRequestKind.EMBED_OTHER)
    if route.startswith("/youtubei/v1/"):
        return YtRequest(YtRequestKind.PLAYER_API)
    for prefix, param in _STATS_PATHS:
        if route == prefix.rstrip("/") or route.startswith(prefix):
            ids = tuple(dict.fromkeys(v for v in query.get(param, []) if yt_policy.is_video_id(v)))
            return YtRequest(YtRequestKind.STATS, ids[:MOST_STATS_IDS])
    if route.startswith(_STATIC_PREFIXES) or route in _STATIC_PATHS:
        return YtRequest(YtRequestKind.STATIC)
    return YtRequest(YtRequestKind.OTHER)


# ---- admin input: "which channel / video do you mean?" ----

_YOUTUBE_HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "www.youtube-nocookie.com", "youtu.be",
})
_HANDLE = re.compile(r"@[A-Za-z0-9._-]{3,30}")


@dataclass(frozen=True)
class ChannelRef:
    channel_id: str | None = None
    handle: str | None = None  # with the leading "@"


def _youtube_url(text: str):
    """urlsplit() of a YouTube URL (scheme optional), or None."""
    candidate = text if "://" in text else "https://" + text
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    return parts if host in _YOUTUBE_HOSTS else None


def parse_channel_input(text: str) -> ChannelRef | None:
    """A channel id (UC...), an @handle, or a channel URL
    (youtube.com/@handle, youtube.com/channel/UC...)."""
    text = (text or "").strip()
    if yt_policy.is_channel_id(text):
        return ChannelRef(channel_id=text)
    if _HANDLE.fullmatch(text):
        return ChannelRef(handle=text)
    parts = _youtube_url(text)
    if parts is None:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if segments and _HANDLE.fullmatch(segments[0]):
        return ChannelRef(handle=segments[0])
    if len(segments) >= 2 and segments[0] == "channel" and yt_policy.is_channel_id(segments[1]):
        return ChannelRef(channel_id=segments[1])
    return None


def parse_video_input(text: str) -> str | None:
    """A video id, or a watch / youtu.be / shorts / embed / live URL."""
    text = (text or "").strip()
    if yt_policy.is_video_id(text):
        return text
    parts = _youtube_url(text)
    if parts is None:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if (parts.hostname or "").lower() == "youtu.be":
        candidate = segments[0] if segments else ""
    elif segments[:1] == ["watch"]:
        candidate = (parse_qs(parts.query).get("v") or [""])[0]
    elif len(segments) >= 2 and segments[0] in ("shorts", "embed", "live", "v"):
        candidate = segments[1]
    else:
        candidate = ""
    return candidate if yt_policy.is_video_id(candidate) else None
