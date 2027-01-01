"""Twitch's live state (internal #152 step B3; design "Live state (controller)",
"Mature labels" and "Telling the parent").

The controller's poll (controller.py) asks Twitch, for every approved
channel, whether it is live and with which labels and category, and
stores the answer in tw_live. The proxy and the Watch page never call
Twitch: they read tw_live through LiveState.read(), which treats a
missing or old answer as unknown, so a stopped poll or an unreachable
Twitch stops playback (design check 5).

Daily, the poll also re-reads each channel's login, display name and
picture (approvals are keyed by Twitch's numeric id, so a renamed channel
keeps working), Twitch's list of labels, and each channel's past
broadcasts (broadcasts.py).

Each live stream that carries a label someone it is approved for is
refused, or is in a blocked category, is recorded in tw_stream_flags
once per stream, for the parent's summary. When a channel has been
flagged in the alert's number of separate streams within its window
(TwitchConfig.alert()), one alert is raised on the Events page, at most
once per window per channel. Nothing about a channel that is not
approved is asked for or stored.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable

import integration_registry as registry
import system_events

from og_integrations.twitch import pictures
from og_integrations.twitch.labels import allowed_labels
from og_integrations.twitch.broadcasts import BroadcastList
from og_integrations.twitch.config import BLOCKED, TwitchConfig
from og_integrations.twitch.helix import HelixClient, HelixError

log = logging.getLogger("twitch.live")

KEY = "twitch"
BATCH = 100  # channels per Get Streams / Get Channel Information / Get Users call
REFRESH_EVERY = timedelta(days=1)
FLAG_DAYS = 30
# How long the categories a stream was seen in are kept: Twitch's
# longest archive (internal #332 step 7).
STREAM_CATEGORY_DAYS = 60
# How long the logs and answered requests are kept, as YouTube's
# (controller/yt_sync.HISTORY_DAYS).
HISTORY_DAYS = 30
# Each table's time column; prune() deletes rows older than HISTORY_DAYS.
# An answered request goes by when it was answered; a stream exception
# is inert once its stream has ended (Twitch streams end within 48
# hours), so the cutoff only keeps the table small.
_HISTORY = (
    ("tw_api_calls", "ts", ""),
    ("tw_watch_events", "ts", ""),
    ("tw_searches", "ts", ""),
    ("tw_requests", "decided_at", " AND status <> 'pending'"),
    ("tw_stream_exceptions", "created_at", ""),
)
_ISO = "%Y-%m-%dT%H:%M:%SZ"


def iso(moment: datetime) -> str:
    """db.now_iso()'s format, so stored times compare as text."""
    return moment.astimezone(timezone.utc).strftime(_ISO)


def parse_iso(text: str | None) -> datetime | None:
    try:
        return datetime.strptime(text or "", _ISO).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _chunks(items: list[str], size: int = BATCH) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def label_ids(value: Any) -> set[str]:
    """Twitch's content_classification_labels: a list of label ids (Get
    Channel Information), or of {"id": ...} objects in some answers."""
    found = set()
    for item in value if isinstance(value, list) else []:
        label = item.get("id") if isinstance(item, dict) else item
        if isinstance(label, str) and label:
            found.add(label)
    return found


@dataclass(frozen=True)
class LiveState:
    """What the poll last saw for one channel, while recent enough to
    trust."""
    channel_id: str
    live: bool
    stream_id: str | None
    started_at: str | None
    title: str | None
    category_id: str | None
    category_name: str | None
    labels: frozenset[str]
    checked_at: str

    @classmethod
    def read(cls, conn: sqlite3.Connection, channel_id: str, *, now: datetime | None = None) -> LiveState | None:
        """The channel's state, or None when it is unknown: never polled,
        or older than the tw_state_max_age_seconds setting, or damaged."""
        row = conn.execute("SELECT * FROM tw_live WHERE channel_id = ?", (channel_id,)).fetchone()
        if row is None:
            return None
        checked = parse_iso(row["checked_at"])
        max_age = timedelta(seconds=TwitchConfig(conn).state_max_age_seconds())
        if checked is None or (now or _utc_now()) - checked > max_age:
            return None
        try:
            labels = json.loads(row["labels"])
        except ValueError:
            return None
        if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
            return None
        return cls(row["channel_id"], bool(row["live"]), row["stream_id"], row["started_at"], row["title"],
                   row["category_id"], row["category_name"], frozenset(labels), row["checked_at"])


@dataclass
class PollSummary:
    channels: int = 0
    live: int = 0
    flagged: int = 0
    alerts: int = 0
    failed: int = 0


class LivePoll:
    """One round of the poll and the daily refreshes, over one
    connection. Each method raises HelixError when Twitch could not
    answer, after storing what did succeed; a channel whose answer is
    missing keeps its old state, which goes stale and so unknown."""

    def __init__(self, conn: sqlite3.Connection, *, client: HelixClient | None = None,
                 now: Callable[[], datetime] = _utc_now) -> None:
        self.conn = conn
        self.now = now
        self.client = client or HelixClient(conn, now=lambda: self.now().timestamp())
        self.broadcasts = BroadcastList(conn, self.client, self.now)

    def active(self) -> bool:
        """Polling is for the household switch on, someone switched on,
        and the Client ID and secret set."""
        return bool(registry.people_switched_on(self.conn, KEY)) and self.client.is_configured()

    def channel_ids(self) -> list[str]:
        return [row[0] for row in self.conn.execute("SELECT channel_id FROM tw_channels ORDER BY channel_id")]

    # ---- live state ----

    def poll(self) -> PollSummary:
        summary = PollSummary()
        first_error: HelixError | None = None
        for chunk in _chunks(self.channel_ids()):
            try:
                streams = self.client.get("streams", [("user_id", c) for c in chunk] + [("first", BATCH)],
                                          purpose="poll")
                channels = self.client.get("channels", [("broadcaster_id", c) for c in chunk], purpose="poll")
            except HelixError as exc:
                first_error = first_error or exc
                summary.failed += len(chunk)
                continue
            live = {s.get("user_id"): s for s in streams.get("data") or [] if isinstance(s, dict)
                    and s.get("type") == "live"}
            info = {c.get("broadcaster_id"): c for c in channels.get("data") or [] if isinstance(c, dict)}
            checked_at = iso(self.now())
            for channel_id in chunk:
                if channel_id not in info:
                    # No answer for it: its state goes stale, so unknown.
                    summary.failed += 1
                    continue
                stream = live.get(channel_id)
                self._store(channel_id, info[channel_id], stream, checked_at)
                summary.channels += 1
                if stream is not None:
                    summary.live += 1
                    self._seen_category(channel_id, stream, checked_at)
                    if self._flag(channel_id, stream, checked_at):
                        summary.flagged += 1
                        if self._alert(channel_id):
                            summary.alerts += 1
        if first_error is not None:
            raise first_error
        return summary

    def _store(self, channel_id: str, channel: dict[str, Any], stream: dict[str, Any] | None,
               checked_at: str) -> None:
        source = stream if stream is not None else channel
        category_id = source.get("game_id") or None
        category_name = (source.get("game_name") or None) if category_id else None
        # The channel's labels and the stream's, if it carries any: more
        # labels can only refuse more.
        labels = label_ids(channel.get("content_classification_labels"))
        if stream is not None:
            labels |= label_ids(stream.get("content_classification_labels"))
        self.conn.execute(
            "INSERT INTO tw_live (channel_id, live, stream_id, started_at, title, category_id, category_name, "
            "labels, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(channel_id) DO UPDATE SET "
            "live = excluded.live, stream_id = excluded.stream_id, started_at = excluded.started_at, "
            "title = excluded.title, category_id = excluded.category_id, "
            "category_name = excluded.category_name, labels = excluded.labels, checked_at = excluded.checked_at",
            (channel_id, int(stream is not None), stream.get("id") if stream else None,
             stream.get("started_at") if stream else None, source.get("title"), category_id, category_name,
             json.dumps(sorted(labels)), checked_at),
        )

    def _seen_category(self, channel_id: str, stream: dict[str, Any], seen_at: str) -> None:
        """The stream's category this round, for what its past broadcast
        played (tw_stream_categories). None set: nothing recorded."""
        stream_id, category_id = stream.get("id"), stream.get("game_id")
        if not stream_id or not category_id:
            return
        self.conn.execute(
            "INSERT INTO tw_stream_categories (stream_id, channel_id, category_id, category_name, first_seen_at, "
            "last_seen_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(stream_id, category_id) DO UPDATE SET "
            "category_name = COALESCE(excluded.category_name, tw_stream_categories.category_name), "
            "last_seen_at = excluded.last_seen_at",
            (stream_id, channel_id, category_id, stream.get("game_name") or None, seen_at, seen_at))

    # ---- the summary ----

    def audience(self, channel_id: str) -> set[int]:
        """The people Twitch is on for that the channel is approved for:
        for everyone, directly, or through one of their devices. A device
        without a person is never switched on (decision.py check 1), so
        it never counts."""
        switched_on = set(registry.people_switched_on(self.conn, KEY))
        everyone = self.conn.execute(
            "SELECT everyone FROM tw_channels WHERE channel_id = ?", (channel_id,)).fetchone()
        people = set(switched_on) if everyone and everyone[0] else set()
        people |= {row[0] for row in self.conn.execute(
            "SELECT user_id FROM tw_channel_users WHERE channel_id = ? "
            "UNION SELECT d.user_id FROM tw_channel_devices cd JOIN devices d ON d.id = cd.device_id "
            "WHERE cd.channel_id = ? AND d.user_id IS NOT NULL", (channel_id, channel_id))}
        return people & switched_on

    def refused_labels(self, channel_id: str, labels: set[str]) -> set[str]:
        """The labels refused for at least one person the channel is
        approved for. A standing exception counts as allowed; a
        one-stream exception doesn't change the summary."""
        if not labels:
            return set()
        refused = set()
        for user_id in self.audience(channel_id):
            refused |= labels - allowed_labels(self.conn, user_id, channel_id)
        return refused

    def _flag(self, channel_id: str, stream: dict[str, Any], seen_at: str) -> bool:
        stream_id = stream.get("id")
        if not stream_id:
            return False
        row = self.conn.execute("SELECT labels, category_id, category_name FROM tw_live WHERE channel_id = ?",
                                (channel_id,)).fetchone()
        labels = self.refused_labels(channel_id, set(json.loads(row["labels"])))
        blocked = row["category_id"] is not None and BLOCKED.has(self.conn, "category", row["category_id"])
        if not labels and not blocked:
            return False
        old = self.conn.execute("SELECT labels FROM tw_stream_flags WHERE channel_id = ? AND stream_id = ?",
                                (channel_id, stream_id)).fetchone()
        if old is not None:
            labels |= set(json.loads(old["labels"]))
        # Counted per stream: one row, its labels gathered over the stream.
        self.conn.execute(
            "INSERT INTO tw_stream_flags (channel_id, stream_id, labels, category_id, category_name, "
            "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(channel_id, stream_id) DO UPDATE SET labels = excluded.labels, "
            "category_id = COALESCE(excluded.category_id, tw_stream_flags.category_id), "
            "category_name = COALESCE(excluded.category_name, tw_stream_flags.category_name), "
            "last_seen_at = excluded.last_seen_at",
            (channel_id, stream_id, json.dumps(sorted(labels)), row["category_id"] if blocked else None,
             row["category_name"] if blocked else None, seen_at, seen_at),
        )
        return True

    def flag_counts(self, days: int) -> dict[str, int]:
        """Separate flagged streams per channel in the last `days` days."""
        since = iso(self.now() - timedelta(days=days))
        return dict(self.conn.execute(
            "SELECT channel_id, COUNT(*) FROM tw_stream_flags WHERE last_seen_at >= ? GROUP BY channel_id",
            (since,)).fetchall())

    def _alert(self, channel_id: str) -> bool:
        """Raise the summarised alert for a channel that has reached the
        threshold, unless it was raised within the window already."""
        setting = TwitchConfig(self.conn).alert()
        if setting is None:
            return False
        streams, days = setting
        count = self.flag_counts(days).get(channel_id, 0)
        if count < streams:
            return False
        since = iso(self.now() - timedelta(days=days))
        last = self.conn.execute("SELECT raised_at FROM tw_alerts WHERE channel_id = ?", (channel_id,)).fetchone()
        if last is not None and last[0] >= since:
            return False
        self.conn.execute(
            "INSERT INTO tw_alerts (channel_id, raised_at) VALUES (?, ?) "
            "ON CONFLICT(channel_id) DO UPDATE SET raised_at = excluded.raised_at", (channel_id, iso(self.now())))
        name = self.conn.execute("SELECT display_name FROM tw_channels WHERE channel_id = ?",
                                 (channel_id,)).fetchone()
        system_events.log_event(
            self.conn, "integrations", "info",
            f"Twitch channel {name[0] if name else channel_id} was refused in {count} separate streams in the "
            f"last {days} days. Review its approval on Integrations > Twitch.",
        )
        return True

    def prune(self) -> int:
        """Delete what has expired (hourly, from the controller): the
        summary's flags, the logs and answered requests. What a parent
        decided is never pruned."""
        cutoff = iso(self.now() - timedelta(days=FLAG_DAYS))
        deleted = self.conn.execute("DELETE FROM tw_stream_flags WHERE last_seen_at < ?", (cutoff,)).rowcount
        cutoff = iso(self.now() - timedelta(days=STREAM_CATEGORY_DAYS))
        deleted += self.conn.execute("DELETE FROM tw_stream_categories WHERE last_seen_at < ?", (cutoff,)).rowcount
        cutoff = iso(self.now() - timedelta(days=HISTORY_DAYS))
        for table, column, extra in _HISTORY:
            deleted += self.conn.execute(f"DELETE FROM {table} WHERE {column} < ?{extra}", (cutoff,)).rowcount
        return deleted + self.broadcasts.prune()

    # ---- the daily refreshes ----

    def labels_due(self) -> bool:
        newest = self.conn.execute("SELECT MAX(read_at) FROM tw_labels").fetchone()[0]
        read = parse_iso(newest)
        return read is None or self.now() - read >= REFRESH_EVERY

    def refresh_labels(self) -> int:
        """Twitch's label list and names. A label Twitch no longer lists
        is dropped from the names; it would show by its id, and is refused
        like any label a person isn't allowed."""
        answer = self.client.get("content_classification_labels", {"locale": "en-US"}, purpose="refresh")
        labels = [(item["id"], item.get("name") or item["id"]) for item in answer.get("data") or []
                  if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]]
        if not labels:
            raise HelixError("Twitch sent an empty label list")
        read_at = iso(self.now())
        self.conn.execute(f"DELETE FROM tw_labels WHERE label_id NOT IN ({', '.join('?' for _ in labels)})",
                          [label_id for label_id, _ in labels])
        self.conn.executemany(
            "INSERT INTO tw_labels (label_id, name, read_at) VALUES (?, ?, ?) ON CONFLICT(label_id) DO UPDATE "
            "SET name = excluded.name, read_at = excluded.read_at",
            [(label_id, name, read_at) for label_id, name in labels],
        )
        return len(labels)

    def channels_due(self) -> list[str]:
        cutoff = iso(self.now() - REFRESH_EVERY)
        return [row[0] for row in self.conn.execute(
            "SELECT channel_id FROM tw_channels WHERE refreshed_at IS NULL OR refreshed_at <= ? "
            "ORDER BY channel_id", (cutoff,))]

    def refresh_channels(self) -> int:
        """Each due channel's login, display name and picture. A channel
        Twitch no longer returns keeps what OptiGate has (it can't be live,
        so nothing plays) and is asked about again tomorrow."""
        refreshed = 0
        for chunk in _chunks(self.channels_due()):
            answer = self.client.get("users", [("id", c) for c in chunk], purpose="refresh")
            read_at = iso(self.now())
            self.conn.execute(
                f"UPDATE tw_channels SET refreshed_at = ? WHERE channel_id IN ({', '.join('?' for _ in chunk)})",
                [read_at, *chunk])
            for user in answer.get("data") or []:
                if not isinstance(user, dict) or user.get("id") not in chunk:
                    continue
                login, name = user.get("login"), user.get("display_name")
                if not isinstance(login, str) or not login:
                    continue
                self.conn.execute(
                    "UPDATE tw_channels SET login = ?, display_name = ?, picture_url = ?, refreshed_at = ? "
                    "WHERE channel_id = ?",
                    (login, name if isinstance(name, str) and name else login,
                     pictures.checked(user.get("profile_image_url")), read_at, user["id"]),
                )
                refreshed += 1
        return refreshed

    # ---- everything due ----

    def run_round(self) -> PollSummary | None:
        """One round, once per poll interval: the daily refreshes when due
        (so a failing refresh is retried at the poll's pace, no faster),
        then the poll, then the past broadcasts when due (after the poll,
        so a broadcast still being streamed is known as live). Every step runs even if an earlier one failed; the
        first error is raised at the end. None while polling is off."""
        if not self.active():
            return None
        first_error: HelixError | None = None
        steps = ((self.labels_due(), self.refresh_labels), (bool(self.channels_due()), self.refresh_channels),
                 (True, self.poll), (bool(self.broadcasts.due()), self.broadcasts.refresh))
        summary = None
        for due, step in steps:
            if not due:
                continue
            try:
                result = step()
            except HelixError as exc:
                first_error = first_error or exc
                continue
            if isinstance(result, PollSummary):
                summary = result
        if first_error is not None:
            raise first_error
        return summary
