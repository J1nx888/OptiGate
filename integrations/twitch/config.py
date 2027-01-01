"""Twitch's settings (internal #152, design "Data model").

Every setting has a default here, so a fresh install stores nothing until
a parent changes something. The Client ID and secret are pasted on the
Twitch admin page and nowhere else; the secret is stored encrypted
(common/stored_secrets.py, listed in backup.py) and is never read with
db.get_setting().
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import db
from curated_tables import BlockList

# The household block list (schema.sql): channels, and categories by
# Twitch's category id. Its category columns stay empty: an entry has no
# parent.
BLOCKED = BlockList("tw_blocked", parent_kind="category", parent_column="category_id",
                    parent_title_column="category_name")

ENABLED_SETTING = "twitch_enabled"
CLIENT_ID_SETTING = "tw_client_id"
CLIENT_SECRET_SETTING = "tw_client_secret"
# helix.py's own state, never backed up: the app access token (stored
# encrypted, bound to the Client ID it was issued to) and Twitch's
# per-minute bucket as its last answer reported it.
APP_TOKEN_SETTING = "tw_app_token"
RATE_LIMIT_SETTING = "tw_rate_limit"
# Whether Twitch took the Client ID and secret in use (common/credential_check.py).
CREDENTIALS_CHECK_SETTING = "tw_credentials_check"
# How often the live poll runs, and how old its answer may be before the
# stream decision treats a channel's state as unknown (design check 5).
POLL_SECONDS_SETTING = "tw_poll_seconds"
STATE_MAX_AGE_SETTING = "tw_state_max_age_seconds"
# The summarised alert (owner decision O5): a channel refused in this many
# separate streams within this many days; 0 streams turns it off.
ALERT_STREAMS_SETTING = "tw_alert_streams"
ALERT_DAYS_SETTING = "tw_alert_days"


@dataclass(frozen=True)
class Bounded:
    """A whole-number setting with its default and allowed range."""
    key: str
    default: int
    low: int
    high: int

    def read(self, conn: sqlite3.Connection) -> int:
        """The stored value, or the default when it is missing or out of
        range: a damaged setting never stops the poll or the alert."""
        try:
            value = int(db.get_setting(conn, self.key) or "")
        except ValueError:
            return self.default
        return value if self.low <= value <= self.high else self.default


class TwitchConfig:
    """The numbers Twitch's code reads, each with its default."""

    POLL_SECONDS = Bounded(POLL_SECONDS_SETTING, 60, 30, 600)
    STATE_MAX_AGE = Bounded(STATE_MAX_AGE_SETTING, 300, 120, 1800)
    ALERT_STREAMS = Bounded(ALERT_STREAMS_SETTING, 3, 0, 50)
    ALERT_DAYS = Bounded(ALERT_DAYS_SETTING, 7, 1, 30)

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def poll_seconds(self) -> int:
        return self.POLL_SECONDS.read(self.conn)

    def state_max_age_seconds(self) -> int:
        return self.STATE_MAX_AGE.read(self.conn)

    def alert(self) -> tuple[int, int] | None:
        """(streams, days), or None when the parent turned the alert off."""
        streams = self.ALERT_STREAMS.read(self.conn)
        return None if streams == 0 else (streams, self.ALERT_DAYS.read(self.conn))
