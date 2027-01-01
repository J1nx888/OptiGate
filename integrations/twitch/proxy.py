"""The proxy's check for Twitch's player host (proxy/authz_helper.py's
_HOST_DECISIONS; design "The embed check", capture C2).

The host is decrypted only while someone is switched on, and only for
bump devices. By whether Twitch is on for the device's person
(decision.managed()):

  - not switched on: allowed, unlogged -- Twitch players on other
    websites keep working on a bump device, as YouTube's do;
  - switched on: by request shape (classify()):
      EMBED_PAGE -> the Referer must be a Watch-page origin (tw_bad_referer
          otherwise, with one stderr line naming the device, the channel
          and the Referer's origin only, as YouTube's internal #266 line), then
          the channel login must be an approved channel's
          (tw_not_approved), then decision.StreamPolicy;
      BROADCAST_PAGE (one past broadcast, internal #332; capture C11) -> the
          same Referer check, then StreamPolicy.decide_broadcast();
      anything else -> denied, tw_blocked_shape: a collection, a channel
          and a video together, several channels, videos or parents, a
          video id that isn't digits, `time=`, a parent that isn't the
          Watch page's host, an unknown query key, any other path. That
          includes Twitch's embed script: the Watch page serves
          OptiGate's own copy (owner decision O4).

A highlight or an upload has the same embed request as a past
broadcast; it is refused because only past broadcasts are ever approved
(broadcasts.py stores `type=archive` only).

The proxy skips the stream decision's "blocked right now" check: it has
no time-zone data for schedules, and the DNS rules deny the player's host
to a device Twitch is blocked for (decision.py).

Rows carry the channel id and its name in series_id/series_name, with
the refused labels or the blocked category after the name, so the Report
shows exactly what refused it (design check 7 and 8). A past broadcast's
row has its title after the channel's name, and the blocked categories
its stream showed while it was live, if any: one a parent approved plays
anyway, and the Report says what was watched (design "Blocked-category
warning").
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from enum import Enum
from urllib.parse import parse_qs, urlsplit

import watch_origin
from access_log_writer import Decision
from proxy_request import RequestLog
from squid_helper import Field

from og_integrations.twitch import decision
from og_integrations.twitch.broadcasts import blocked_categories
from og_integrations.twitch.decision import StreamPolicy, channel_id_for_login, label_names

BAD_REFERER = "tw_bad_referer"
BLOCKED_SHAPE = "tw_blocked_shape"

# The embed page's query (capture C2): one channel, or one past broadcast
# (C11), and one parent, and these, each at most once. Anything else is
# another shape.
_OPTIONAL = ("autoplay", "muted", "width", "height", "referrer")
_VIDEO_ID = re.compile(r"[0-9]{1,20}")


class RequestKind(Enum):
    EMBED_PAGE = "embed_page"
    BROADCAST_PAGE = "broadcast_page"
    OTHER = "other"


@dataclass(frozen=True)
class Request:
    kind: RequestKind
    login: str | None = None
    parent: str | None = None
    video_id: str | None = None


def classify(path: str) -> Request:
    """The request's shape from its path and query as Twitch is sent them,
    not decoded (internal #823). Only `/` with exactly
    `channel` or `video`, `parent` and the optional keys above is an
    embed page; a repeated key, a blank channel or parent, a video id
    that isn't digits, or any other key or path is OTHER."""
    try:
        route, _, raw_query = path.partition("?")
        query = parse_qs(raw_query, keep_blank_values=True, strict_parsing=bool(raw_query))
    except ValueError:
        return Request(RequestKind.OTHER)
    target = "video" if "video" in query else "channel"
    if route != "/" or not {target, "parent"} <= set(query) or set(query) - {target, "parent", *_OPTIONAL}:
        return Request(RequestKind.OTHER)
    if any(len(values) != 1 for values in query.values()):
        return Request(RequestKind.OTHER)
    value, parent = query[target][0], query["parent"][0]
    if not value or not parent:
        return Request(RequestKind.OTHER)
    if target == "video":
        if not _VIDEO_ID.fullmatch(value):
            return Request(RequestKind.OTHER)
        return Request(RequestKind.BROADCAST_PAGE, parent=parent, video_id=value)
    return Request(RequestKind.EMBED_PAGE, value, parent)


def _watch_hosts(conn) -> set[str]:
    return {urlsplit(origin).hostname for origin in watch_origin.watch_origins(conn)}


def _detail(found: decision.StreamDecision, conn) -> str | None:
    """What refused the stream, for the log row: the label names or the
    category."""
    if found.labels:
        return ", ".join(label_names(conn, found.labels).values())
    if found.category is not None:
        return found.category[1] or found.category[0]
    return None


def _from_watch_page(conn, referer, device_id, what: str) -> bool:
    """Whether the Referer is a Watch-page origin; if not, one stderr line
    with what the browser sent instead, origin only (as YouTube's
    internal #266)."""
    if watch_origin.referer_origin(referer) in watch_origin.watch_origins(conn):
        return True
    print(f"authz {BAD_REFERER}: device={device_id} {what} referer={watch_origin.describe_referer(referer)}",
          file=sys.stderr, flush=True)
    return False


def _broadcast(conn, device, video_id: str, referer, row, device_id) -> Decision:
    """One past broadcast's embed page: the Referer, then the broadcast
    decision."""
    if not _from_watch_page(conn, referer, device_id, f"video={video_id}"):
        return Decision.deny(row(False, BAD_REFERER))
    found = StreamPolicy(conn, check_blocked_now=False).decide_broadcast(device, video_id)
    if found.reason == decision.NOT_MANAGED:  # switched off a moment ago
        return Decision.allow()
    name = None
    if found.channel_id is not None:
        channel = conn.execute("SELECT display_name FROM tw_channels WHERE channel_id = ?",
                               (found.channel_id,)).fetchone()
        name = channel["display_name"] if channel is not None else found.channel_id
        if found.title:
            name = f"{name}: {found.title}"
        blocked = blocked_categories(conn, video_id)
        if blocked:
            name = f"{name} (blocked category {', '.join(blocked)})"
    return Decision(found.allowed, (row(found.allowed, found.reason, found.channel_id, name),))


def decide(conn, device, user, hostname, path, referer, client_ip, local_ip, method="-") -> Decision:
    """authz_helper's embed check for Twitch's player. `local_ip`, the
    address the device connected to, and `method`, the request's, are part
    of every embed check's arguments; Twitch needs neither."""
    if not decision.managed(conn, device):
        return Decision.allow()

    log = RequestLog.of(device, user, hostname, path, client_ip)
    row = log.entry
    device_id = log.device_id

    request = classify(path.raw) if isinstance(path, Field) else Request(RequestKind.OTHER)
    if request.kind is RequestKind.OTHER or request.parent.lower() not in _watch_hosts(conn):
        return Decision.deny(row(False, BLOCKED_SHAPE))

    if request.kind is RequestKind.BROADCAST_PAGE:
        return _broadcast(conn, device, request.video_id, referer, row, device_id)

    channel_id = channel_id_for_login(conn, request.login)
    if not _from_watch_page(conn, referer, device_id, f"channel={channel_id or '-'}"):
        return Decision.deny(row(False, BAD_REFERER, channel_id))
    if channel_id is None:
        return Decision.deny(row(False, decision.NOT_APPROVED))

    found = StreamPolicy(conn, check_blocked_now=False).decide(device, channel_id)
    if found.reason == decision.NOT_MANAGED:  # switched off a moment ago
        return Decision.allow()
    channel = conn.execute("SELECT display_name FROM tw_channels WHERE channel_id = ?", (channel_id,)).fetchone()
    name = channel["display_name"] if channel is not None else request.login
    detail = _detail(found, conn)
    return Decision(found.allowed, (row(found.allowed, found.reason, channel_id,
                                        f"{name} ({detail})" if detail else name),))
