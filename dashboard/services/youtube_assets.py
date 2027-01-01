"""OptiGate's own copies of YouTube's IFrame Player API scripts (plan
decision P11). The Watch page loads /watch/yt/iframe_api.js, which loads
/watch/yt/www-widgetapi.js -- so a Curated device never needs
www.youtube.com, which its stage denies at DNS.

YouTube's loader (https://www.youtube.com/iframe_api, ~1 KB) holds one
escaped URL to the versioned widget script; the copy we serve has that URL
rewritten to ours. Refreshed lazily when older than a day; a failed
refresh keeps serving the last good copy."""
from __future__ import annotations

import re

import db
from services.vendor_copy import VendorCopy

LOADER_URL = "https://www.youtube.com/iframe_api"
LOADER = "iframe_api.js"
WIDGET = "www-widgetapi.js"
LOCAL_PREFIX = "/watch/yt/"
NAMES = (LOADER, WIDGET)
REFRESH_SECONDS = 24 * 60 * 60
MAX_BYTES = 512 * 1024
TIMEOUT = 10.0
# The widget URL as it appears inside the loader: https:\/\/www.youtube.com\/s\/player\/<ver>\/...
_WIDGET_URL = re.compile(
    r"https:\\/\\/www\.youtube\.com\\/s\\/player\\/[A-Za-z0-9_-]+\\/www-widgetapi\.vflset\\/www-widgetapi\.js"
)


class AssetError(RuntimeError):
    pass


_COPY = VendorCopy("YouTube's IFrame API scripts", max_bytes=MAX_BYTES, timeout=TIMEOUT, error=AssetError)
_OPENER = _COPY.opener


def refresh(conn) -> None:
    loader = _COPY.fetch(LOADER_URL).decode("utf-8")
    match = _WIDGET_URL.search(loader)
    if match is None:
        raise AssetError("YouTube's IFrame API loader no longer has the expected widget URL")
    widget_url = match.group(0).replace("\\/", "/")
    widget = _COPY.fetch(widget_url)
    local = (LOCAL_PREFIX + WIDGET).replace("/", "\\/")
    rewritten = loader.replace(match.group(0), local)
    now = db.now_iso()
    with db.transaction(conn):
        for name, body, source in ((LOADER, rewritten.encode("utf-8"), LOADER_URL), (WIDGET, widget, widget_url)):
            conn.execute(
                "INSERT INTO yt_assets (name, body, source_url, fetched_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET body = excluded.body, source_url = excluded.source_url, "
                "fetched_at = excluded.fetched_at",
                (name, body, source, now),
            )


def get(conn, name: str) -> bytes | None:
    """The asset's body, refreshing it first when missing or stale (one
    refresh at a time; others serve what's stored)."""
    if name not in NAMES:
        return None
    row = conn.execute("SELECT body, fetched_at FROM yt_assets WHERE name = ?", (name,)).fetchone()
    stale = row is None or row["fetched_at"] < db.iso_secs_ago(REFRESH_SECONDS)
    if stale:
        _COPY.refresh_unless_busy(lambda: refresh(conn))
        row = conn.execute("SELECT body, fetched_at FROM yt_assets WHERE name = ?", (name,)).fetchone()
    return bytes(row["body"]) if row is not None else None
