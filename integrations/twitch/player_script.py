"""OptiGate's own copy of Twitch's embed script (owner decision O4;
design "The Watch page"). The Watch page loads it from its own origin,
so its script policy stays 'self' and Twitch can't change the code
running in a child's Watch page unnoticed.

Checked before the build (2026-10-23, tracking.md B8a): the script makes
one iframe on player.twitch.tv (or embed.twitch.tv for the all-in-one
embed, which the page never uses) and loads no further scripts; it takes
player messages only from that iframe's window.

Twitch's developer terms allow keeping a copy of its program materials
for 24 hours without passing it on, so the copy is refreshed when older
than REFRESH_SECONDS and never served once older than MAX_AGE_SECONDS:
a failed refresh keeps serving the last good copy until then. Twitch
being unreachable that long means its player couldn't play anyway.
The copy is served unchanged; a changed script is logged on the Events
page.
"""
from __future__ import annotations

import hashlib
import sqlite3
from typing import Callable

import db
import system_events
from services.vendor_copy import VendorCopy

URL = "https://player.twitch.tv/js/embed/v1.js"
NAME = "embed-v1.js"
REFRESH_SECONDS = 20 * 60 * 60
MAX_AGE_SECONDS = 24 * 60 * 60
MAX_BYTES = 256 * 1024
TIMEOUT = 10.0
# What the Watch page calls: a copy without them isn't the player script.
_EXPECTED = (b"Twitch", b"Player", b"getChannel")


class ScriptError(RuntimeError):
    pass


_COPY = VendorCopy("Twitch's embed script", max_bytes=MAX_BYTES, timeout=TIMEOUT, error=ScriptError)
_OPENER = _COPY.opener
_fetch = _COPY.fetch


class PlayerScript:
    """The stored copy over one connection. `fetch` is for tests."""

    def __init__(self, conn: sqlite3.Connection, fetch: Callable[[str], bytes] | None = None) -> None:
        self.conn = conn
        self.fetch = fetch or _fetch

    def body(self) -> bytes | None:
        """The script, refreshing it first when missing or older than
        REFRESH_SECONDS (one refresh at a time; others use what is
        stored). None when there is no copy younger than MAX_AGE_SECONDS."""
        row = self._row()
        stale = row is None or row["fetched_at"] < db.iso_secs_ago(REFRESH_SECONDS)
        if stale:
            _COPY.refresh_unless_busy(self.refresh)
            row = self._row()
        if row is None or row["fetched_at"] < db.iso_secs_ago(MAX_AGE_SECONDS):
            return None
        return bytes(row["body"])

    def refresh(self) -> None:
        body = self.fetch(URL)
        if not all(marker in body for marker in _EXPECTED):
            raise ScriptError("Twitch's embed script no longer looks like the player script")
        digest = hashlib.sha256(body).hexdigest()
        before = self._row()
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO tw_assets (name, body, sha256, source_url, fetched_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET body = excluded.body, sha256 = excluded.sha256, "
                "source_url = excluded.source_url, fetched_at = excluded.fetched_at",
                (NAME, body, digest, URL, db.now_iso()))
            if before is not None and before["sha256"] != digest:
                system_events.log_event(
                    self.conn, "integrations", "info",
                    f"Twitch's embed script changed (sha256 {before['sha256'][:12]} -> {digest[:12]}). "
                    "The Watch page uses the new copy.")

    def _row(self) -> sqlite3.Row | None:
        return self.conn.execute("SELECT body, sha256, fetched_at FROM tw_assets WHERE name = ?",
                                 (NAME,)).fetchone()
