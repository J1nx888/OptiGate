#!/usr/bin/env python3
"""Classify Crunchyroll request URLs for the authz helper.

This module performs no network I/O and stores no state. It only decides
what kind of request a (decrypted, bump-mode) URL is, and whether it carries
one or more Crunchyroll object IDs that need show-level resolution.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit, urlunsplit
from enum import Enum


class RequestKind(Enum):
    SERIES_PAGE = "series_page"
    WATCH_PAGE = "watch_page"
    PLAYBACK = "playback"
    UP_NEXT = "up_next"
    CMS_OBJECTS = "cms_objects"
    BLOCKED_SHAPE = "blocked_shape"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class ClassifiedRequest:
    kind: RequestKind
    ids: tuple[str, ...] = ()


SERIES_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/series/([A-Za-z0-9]+)"
    r"(?:/[^?#]*)?(?:\?[^#]*)?(?:#.*)?$",
    re.IGNORECASE,
)

WATCH_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/watch/([A-Za-z0-9]+)"
    r"(?:/[^?#]*)?(?:\?[^#]*)?(?:#.*)?$",
    re.IGNORECASE,
)

PLAYBACK_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/playback/"
    r"v\d+/"
    r"(?:(?:manifest|token)/)?"
    r"([A-Za-z0-9]+)"
    r"(?:/.*)?$",
    re.IGNORECASE,
)

CMS_OBJECTS_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/content/v\d+/cms/objects/"
    r"([A-Za-z0-9]+(?:,[A-Za-z0-9]+)*)(?:\?[^#]*)?(?:#.*)?$",
    re.IGNORECASE,
)

# A single series' own metadata (title/description/thumbnail) and its
# seasons list -- the same "just metadata, matches v1 behavior" case
# CMS_OBJECTS already is, just for /cms/series/ instead of /cms/objects/.
# Classified as CMS_OBJECTS below (same treatment, not a separate kind)
# since there's nothing to gate here: this is descriptive information
# about a show, not a way to watch it. Missing entirely before
# 2026-09-18 -- fell through to OTHER's static path allowlist instead,
# denying it outright for every device regardless of show approval,
# since defaults.py's seeded path list was never given this shape.
CMS_SERIES_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/content/v\d+/cms/series/"
    r"([A-Za-z0-9]+)(?:/seasons)?(?:\?[^#]*)?(?:#.*)?$",
    re.IGNORECASE,
)

# The "continue watching" / "next episode" feed for a series page --
# recommendation/discovery metadata (title, thumbnail, episode number),
# not a way to watch anything itself. Treated as always-allowed by
# authz_helper.py (like CMS_OBJECTS/CMS_SERIES), matching the owner's
# 2026-09-19 policy: browsing/discovering any show is fine, only
# actually watching (WATCH_PAGE/PLAYBACK) requires approval. Confirmed
# live 2026-09-18 that this feed fires for MANY shows at once (a
# homepage's "up next" widget touches every show it recommends, not
# just ones the user deliberately opened) -- back when this was
# approval-gated, that meant browsing the homepage alone generated
# `show_not_approved` deny-report entries for shows nobody had actually
# tried to watch, which is what surfaced this policy question. The id in
# the URL is an EPISODE/media id (the episode just finished), NOT a
# series id -- e.g. `GT00371630` doesn't match any approved show's
# actual series id shape (e.g. `GYEXQKJG6`) -- irrelevant now that this
# kind doesn't need show-level resolution at all, but left documented in
# case a future change ever needs to resolve these ids again.
UP_NEXT_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/content/v\d+/discover/up_next/"
    r"([A-Za-z0-9]+)(?:\?[^#]*)?(?:#.*)?$",
    re.IGNORECASE,
)

# The episode list for one season of a series -- metadata (episode
# titles/thumbnails/numbers), not a way to watch anything, same
# reasoning as CMS_OBJECTS/CMS_SERIES above. Missing entirely before
# 2026-09-19: fell through to OTHER's static path allowlist, denying a
# season's episode list outright regardless of show approval -- the
# actual cause of a real "series page loads but shows Videos Aren't
# available" report for an ALREADY-approved show, since this endpoint
# is what a series page's own frontend calls to populate the episode
# grid, distinct from CMS_SERIES_URL_RE's own series-metadata/seasons-
# list call above.
CMS_SEASON_EPISODES_URL_RE = re.compile(
    r"^https://www\.crunchyroll\.com/content/v\d+/cms/seasons/"
    r"([A-Za-z0-9]+)/episodes(?:\?[^#]*)?(?:#.*)?$",
    re.IGNORECASE,
)

GUARDED_MARKERS = (
    "/watch/",
    "/playback/",
    "/cms/objects/",
    "/cms/series/",
    "/cms/seasons/",
    "/discover/up_next/",
)


def classify(url: str) -> ClassifiedRequest:
    """Classify one decrypted Crunchyroll-domain request URL.

    Fail-closed rule: if a URL looks like a guarded route but doesn't match
    a supported safe shape, it's BLOCKED_SHAPE instead of OTHER, so an
    unrecognized variant of a sensitive endpoint doesn't slip through as a
    plain page view.
    """
    if not isinstance(url, str) or not url:
        return ClassifiedRequest(RequestKind.BLOCKED_SHAPE)

    # Classify the path the origin will actually serve, not the raw text
    # (internal #53): `/pl%61yback/...` matched no shape and no guarded marker,
    # so it fell to OTHER and loose path rules, and `/watch/<approved>/../
    # <other>` was attributed to the approved id. Percent-decode the path
    # and collapse repeated slashes before matching; a `.`/`..` segment
    # has no legitimate use here and is blocked outright.
    parts = urlsplit(url)
    path = unquote(parts.path)
    if any(segment in (".", "..") for segment in path.split("/")):
        return ClassifiedRequest(RequestKind.BLOCKED_SHAPE)
    path = re.sub(r"/{2,}", "/", path)
    if path != parts.path:
        url = urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))

    match = SERIES_URL_RE.fullmatch(url)
    if match:
        return ClassifiedRequest(RequestKind.SERIES_PAGE, (match.group(1).upper(),))

    match = WATCH_URL_RE.fullmatch(url)
    if match:
        return ClassifiedRequest(RequestKind.WATCH_PAGE, (match.group(1).upper(),))

    match = PLAYBACK_URL_RE.fullmatch(url)
    if match:
        return ClassifiedRequest(RequestKind.PLAYBACK, (match.group(1).upper(),))

    match = UP_NEXT_URL_RE.fullmatch(url)
    if match:
        return ClassifiedRequest(RequestKind.UP_NEXT, (match.group(1).upper(),))

    match = CMS_OBJECTS_URL_RE.fullmatch(url)
    if match:
        ids = tuple(part.upper() for part in match.group(1).split(',') if part)
        if not ids:
            return ClassifiedRequest(RequestKind.BLOCKED_SHAPE)
        return ClassifiedRequest(RequestKind.CMS_OBJECTS, ids)

    match = CMS_SERIES_URL_RE.fullmatch(url)
    if match:
        # Same metadata-only treatment as CMS_OBJECTS above, not a
        # separate kind -- see CMS_SERIES_URL_RE's own comment.
        return ClassifiedRequest(RequestKind.CMS_OBJECTS, (match.group(1).upper(),))

    match = CMS_SEASON_EPISODES_URL_RE.fullmatch(url)
    if match:
        # Same metadata-only treatment as CMS_OBJECTS above, not a
        # separate kind -- see CMS_SEASON_EPISODES_URL_RE's own comment.
        return ClassifiedRequest(RequestKind.CMS_OBJECTS, (match.group(1).upper(),))

    lowered = url.casefold()
    if any(marker in lowered for marker in GUARDED_MARKERS):
        return ClassifiedRequest(RequestKind.BLOCKED_SHAPE)

    return ClassifiedRequest(RequestKind.OTHER)
