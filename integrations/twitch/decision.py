"""Twitch's stream decision (internal #152 step B4; design "The stream
decision", "Mature labels", "Category block list", "Blocked streams and
exceptions").

One function, so the proxy (B5), the Watch page's API (B8) and the
admin preview (B7) always agree on whether a device may play an approved
channel's stream right now, and why not. The checks, in order:

  1. Twitch is on for the household and for the device's person;
     otherwise not managed: allowed without further checks, as for
     YouTube. A device with no person is never switched on (shared
     devices are out of scope, internal #150), and the DNS rules leave it
     alone too (controller/dns_rules.py).
  2. Twitch isn't blocked for the device right now by a category,
     schedule or domain rule (site_policy over the registry's blocking
     hosts)                                           -> tw_blocked_now
  3. the channel isn't on the household block list    -> tw_blocked_by_parent
  4. the channel is approved for everyone, the person, the device's
     group or the device                              -> tw_not_approved
  5. the live poll's answer is there and recent       -> tw_state_unknown
  6. the channel is live                              -> tw_not_live
  7. the stream's category isn't blocked, or a stream exception for it
     names that category                              -> tw_category_blocked
  8. every label is allowed for the person, or lifted on this channel by
     a standing exception, or for this stream by a stream exception
                                                      -> tw_label_refused

Checks 7 and 8 record which category and which labels, so the reason
shown to the child and logged for the parent is exact. A stream with no
category passes check 7 (owner decision) and is marked `no_category`.

A past broadcast (internal #332, design the internal design notes
"The checks at play time") has checks 1-4 for its channel, then:

  5. the broadcast is approved                        -> tw_broadcast_not_approved
  6. Twitch still listed it at the last read          -> tw_broadcast_gone

Its live state, category and labels aren't checked: Twitch gives none
for a past broadcast, and the parent's approval stands in for them. A
blocked category the stream was seen in warns the parent at approval
time; it doesn't stop an approved broadcast.

Check 2 needs the schedules' time zones, which the proxy doesn't carry
(as for YouTube, common/yt_block.py): the proxy skips it, and the DNS
rules deny the player's host to a device Twitch is blocked for right now
(integration_registry.Embed.dns_deny_hosts()).

Reads OptiGate's own tables only; never calls Twitch.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping

import integration_registry as registry
from curated_scope import CuratedScope, ScopeTables
from integration_categories import CategoryScope
from site_policy import SitePolicy

from og_integrations.twitch.config import BLOCKED
from og_integrations.twitch.labels import allowed_labels, stored_labels
from og_integrations.twitch.live import KEY, LiveState

# Twitch's approval kind and its tables (curated_scope.py).
SCOPE = CuratedScope({
    "channel": ScopeTables("tw_channels", "channel_id", "tw_channel_users", "tw_channel_groups",
                           "tw_channel_devices"),
})

NOT_MANAGED = "tw_not_managed"
APPROVED = "tw_channel_approved"
# Allowed only because a stream exception lifted a label or the category.
STREAM_EXCEPTION = "tw_stream_exception"
BLOCKED_NOW = "tw_blocked_now"
BLOCKED_BY_PARENT = "tw_blocked_by_parent"
NOT_APPROVED = "tw_not_approved"
STATE_UNKNOWN = "tw_state_unknown"
NOT_LIVE = "tw_not_live"
CATEGORY_BLOCKED = "tw_category_blocked"
LABEL_REFUSED = "tw_label_refused"
BROADCAST_APPROVED = "tw_broadcast_approved"
BROADCAST_NOT_APPROVED = "tw_broadcast_not_approved"
BROADCAST_GONE = "tw_broadcast_gone"

# Twitch login names: letters, digits and underscores, up to 25.
_LOGIN = re.compile(r"[a-z0-9_]{1,25}")


@dataclass(frozen=True)
class StreamDecision:
    allowed: bool
    reason: str
    channel_id: str
    # The live poll's answer, once checks 1-4 passed and it was known.
    state: LiveState | None = None
    # Check 2: (kind, name) of the rule blocking Twitch right now.
    blocked_by: tuple[str, str] | None = None
    # Check 7: the blocked category (id, name).
    category: tuple[str, str | None] | None = None
    # Check 8: the refused label ids, sorted.
    labels: tuple[str, ...] = ()
    # A live stream with no category: the block list can't apply to it.
    no_category: bool = False


@dataclass(frozen=True)
class BroadcastDecision:
    allowed: bool
    reason: str
    video_id: str
    # None: OptiGate knows no broadcast or approval by this id.
    channel_id: str | None = None
    title: str | None = None
    # Check 2: (kind, name) of the rule blocking Twitch right now.
    blocked_by: tuple[str, str] | None = None


def _broadcast_decision(video_id: str, channel_id: str, title: str | None, approved: bool, gone: bool,
                        refusal: tuple[str, tuple[str, str] | None] | None) -> BroadcastDecision:
    """Checks 5 and 6, after `refusal` (StreamPolicy._channel_refusal's
    answer for the broadcast's channel)."""
    if refusal is not None:
        reason, blocked_by = refusal
        return BroadcastDecision(reason == NOT_MANAGED, reason, video_id, channel_id, title, blocked_by)
    if not approved:
        return BroadcastDecision(False, BROADCAST_NOT_APPROVED, video_id, channel_id, title)
    if gone:
        return BroadcastDecision(False, BROADCAST_GONE, video_id, channel_id, title)
    return BroadcastDecision(True, BROADCAST_APPROVED, video_id, channel_id, title)


def managed(conn: sqlite3.Connection, device: Mapping[str, Any] | None) -> bool:
    """Check 1: Twitch is on for the household and for the device's
    person. Read fresh, so a switch applies to the very next request."""
    return device is not None and registry.enabled_for_user(conn, KEY, device["user_id"])


def channel_id_for_login(conn: sqlite3.Connection, login: str | None) -> str | None:
    """The approved channel a login name belongs to, or None: not a login
    name, or no approved channel has it (a row exists only while a
    channel is approved for someone). Login names are compared in lower
    case, as Twitch keeps them."""
    login = (login or "").lower()
    if not _LOGIN.fullmatch(login):
        return None
    row = conn.execute("SELECT channel_id FROM tw_channels WHERE lower(login) = ?", (login,)).fetchone()
    return None if row is None else row["channel_id"]


def label_names(conn: sqlite3.Connection, label_ids) -> dict[str, str]:
    """Each label's name as Twitch last gave it; one OptiGate hasn't seen
    yet is shown by its id."""
    names = {row["label_id"]: row["name"] for row in conn.execute("SELECT label_id, name FROM tw_labels")}
    return {label: names.get(label, label) for label in label_ids}


class StreamPolicy:
    """The decision over one connection, for one request. `check_blocked_now=False`
    skips check 2, for the proxy (see the module docstring). `now` is the
    wall time for the age of the live state and for schedules. Checks 1
    and 2 are the device's, not the channel's: worked out once per device
    and kept, since a page's list asks about every approved channel (GH
    #463)."""

    def __init__(self, conn: sqlite3.Connection, *, check_blocked_now: bool = True,
                 now: datetime | None = None) -> None:
        self.conn = conn
        self.check_blocked_now = check_blocked_now
        self.now = now
        self._device_refusals: dict[int, tuple[str, tuple[str, str] | None] | None] = {}

    def _device_refusal(self, device: Mapping[str, Any]) -> tuple[str, tuple[str, str] | None] | None:
        """Checks 1 and 2, kept per device id."""
        key = device["id"]

        if key is not None and key in self._device_refusals:
            return self._device_refusals[key]

        found = self._device_checks(device)

        if key is not None:
            self._device_refusals[key] = found

        return found

    def _device_checks(self, device: Mapping[str, Any]) -> tuple[str, tuple[str, str] | None] | None:
        if not managed(self.conn, device):
            return NOT_MANAGED, None

        if self.check_blocked_now and device["id"] is not None:
            entry = registry.get(KEY)
            found = SitePolicy(self.conn).first_block(device, entry.embed.blocking_hosts, self.now,
                                                      CategoryScope(self.conn, entry))
            if found is not None:
                return BLOCKED_NOW, (found.kind, found.name)

        return None

    def _channel_refusal(self, device: Mapping[str, Any],
                         channel_id: str) -> tuple[str, tuple[str, str] | None] | None:
        """Checks 1-4, shared by streams and past broadcasts: (reason,
        what blocks Twitch now) for the first that fails, NOT_MANAGED for
        a device Twitch isn't on for, or None when all pass."""
        device_refusal = self._device_refusal(device)

        if device_refusal is not None:
            return device_refusal

        if BLOCKED.has(self.conn, "channel", channel_id):
            return BLOCKED_BY_PARENT, None

        if not SCOPE.approved_for(self.conn, "channel", channel_id, device):
            return NOT_APPROVED, None
        return None

    def decide(self, device: Mapping[str, Any], channel_id: str) -> StreamDecision:
        """Whether `device` (a devices row: id, user_id, group_id) may play
        `channel_id`'s stream now."""
        user_id = device["user_id"]
        refusal = self._channel_refusal(device, channel_id)
        if refusal is not None:
            reason, blocked_by = refusal
            return StreamDecision(reason == NOT_MANAGED, reason, channel_id, blocked_by=blocked_by)

        state = LiveState.read(self.conn, channel_id, now=self.now)
        if state is None:
            return StreamDecision(False, STATE_UNKNOWN, channel_id)
        if not state.live or not state.stream_id:
            return StreamDecision(False, NOT_LIVE, channel_id, state)

        no_category = state.category_id is None
        lifted_labels, lifted_categories = self._stream_exceptions(device, channel_id, state.stream_id)
        excepted = False

        if not no_category and self._category_blocked(state.category_id):
            if state.category_id not in lifted_categories:
                return StreamDecision(False, CATEGORY_BLOCKED, channel_id, state,
                                      category=(state.category_id, state.category_name))
            excepted = True

        refused = set(state.labels) - self._allowed_labels(user_id, channel_id)
        if refused - lifted_labels:
            return StreamDecision(False, LABEL_REFUSED, channel_id, state,
                                  labels=tuple(sorted(refused - lifted_labels)), no_category=no_category)
        excepted = excepted or bool(refused)

        return StreamDecision(True, STREAM_EXCEPTION if excepted else APPROVED, channel_id, state,
                              no_category=no_category)

    def decide_broadcast(self, device: Mapping[str, Any], video_id: str) -> BroadcastDecision:
        """Whether `device` may play the past broadcast `video_id`: checks
        1-4 for its channel, then 5 and 6. A broadcast OptiGate doesn't
        know is refused as not approved, without a channel to check (a
        switched-off person's device is still not managed)."""
        row = self.conn.execute(
            "SELECT b.channel_id, b.title, b.gone_since, a.video_id IS NOT NULL AS approved FROM tw_broadcasts b "
            "LEFT JOIN tw_broadcast_approvals a ON a.video_id = b.video_id WHERE b.video_id = ?",
            (video_id,)).fetchone()
        if row is None:
            # An approval whose broadcast isn't (or is no longer) read: a
            # restored one waits for the daily read to look it up.
            approval = self.conn.execute("SELECT channel_id FROM tw_broadcast_approvals WHERE video_id = ?",
                                         (video_id,)).fetchone()
            if approval is None:
                if not managed(self.conn, device):
                    return BroadcastDecision(True, NOT_MANAGED, video_id)
                return BroadcastDecision(False, BROADCAST_NOT_APPROVED, video_id)
            channel_id, title, gone, approved = approval["channel_id"], None, True, True
        else:
            channel_id, title, gone, approved = (row["channel_id"], row["title"], row["gone_since"] is not None,
                                                 bool(row["approved"]))
        return _broadcast_decision(video_id, channel_id, title, approved, gone,
                                   self._channel_refusal(device, channel_id))

    def decide_broadcasts(self, device: Mapping[str, Any], channel_id: str,
                          rows: Iterable[Mapping[str, Any]]) -> list[BroadcastDecision]:
        """decide_broadcast() for each of one channel's broadcasts (rows
        with video_id, title, approved and gone_since), with checks 1-4
        run once: the Watch page's list."""
        refusal = self._channel_refusal(device, channel_id)
        return [_broadcast_decision(row["video_id"], channel_id, row["title"], bool(row["approved"]),
                                    row["gone_since"] is not None, refusal) for row in rows]

    def unlifted_labels(self, device: Mapping[str, Any], channel_id: str, state: LiveState) -> tuple[str, ...]:
        """The stream's labels the device's person isn't allowed and no
        exception lifts, sorted: what check 8 would refuse. For a stream
        that check 7 already refused, so a request names everything a
        parent must lift (the Watch page, B8)."""
        lifted, _ = self._stream_exceptions(device, channel_id, state.stream_id or "")
        return tuple(sorted(set(state.labels) - self._allowed_labels(device["user_id"], channel_id) - lifted))

    def refused_labels(self, user_id: int | None, channel_id: str, labels) -> set[str]:
        """Which of `labels` the person isn't allowed on this channel
        (their labels and the channel's standing exceptions; stream
        exceptions aside): kid search leaves out a live channel with any."""
        return set(labels) - self._allowed_labels(user_id, channel_id)

    def _category_blocked(self, category_id: str) -> bool:
        return BLOCKED.has(self.conn, "category", category_id)

    def _allowed_labels(self, user_id: int | None, channel_id: str) -> set[str]:
        """The person's allowed labels and this channel's standing
        exceptions for them. No person: none (design "Mature labels")."""
        if user_id is None:
            return set()
        return allowed_labels(self.conn, user_id, channel_id)

    def _stream_exceptions(self, device: Mapping[str, Any], channel_id: str,
                           stream_id: str) -> tuple[set[str], set[str]]:
        """The labels and categories this stream's exceptions lift for the
        person (or, recorded under the device, for the device). Each lifts
        exactly what it names; a new broadcast has a new stream id, so
        an old exception matches nothing."""
        user_id = device["user_id"] if device["user_id"] is not None else -1
        device_id = device["id"] if device["id"] is not None else -1
        labels: set[str] = set()
        categories: set[str] = set()
        for row in self.conn.execute(
                "SELECT labels, category_id FROM tw_stream_exceptions WHERE channel_id = ? AND stream_id = ? "
                "AND (user_id = ? OR device_id = ?)", (channel_id, stream_id, user_id, device_id)):
            labels |= stored_labels(row["labels"])
            if row["category_id"] is not None:
                categories.add(row["category_id"])
        return labels, categories
