"""Integrations > Twitch (internal #152 step B7; design "Admin page", "Twitch
access and the secret", "Mature labels", "Category block list",
"Blocked streams and exceptions", "Telling the parent"). The service
behind webapi.py; loaded by the dashboard only.

The household switch, the Client ID and secret, who Twitch is on for
with their label switches and search settings, channel approvals with
their standing exceptions, the block list (channels and categories),
kids' requests (a channel, or one stream despite a label or a blocked
category), the one-stream exceptions while they last, and the alert.

The secret is write-only: it is stored encrypted (stored_secrets), never
returned, and never put in a message. Lookups on Twitch happen before the
write transaction, so a slow Twitch never holds the database lock.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlsplit

import db
from integration_categories import CategoryScope
import integration_registry as registry
import integration_switch as switch
import stored_secrets
import system_events
import watch_origin
from integration_news import IntegrationNews
from services.admin import display_name as admin_name
from services import curated_requests
from services.access import AccessSelection
from services.dns_apply import apply_note
from services.person_devices import PersonDevices
from services.result import Notice, ServiceError, chain, not_found
from services.timefmt import household_tz, iso_utc

from og_integrations.twitch import config, helix, pictures
from og_integrations.twitch.config import TwitchConfig
from og_integrations.twitch.decision import SCOPE
from og_integrations.twitch.labels import stored_labels
from og_integrations.twitch.live import KEY, LivePoll, LiveState

log = logging.getLogger("dashboard")

# Twitch's Client IDs and secrets are 30 lower-case letters and digits;
# a little leeway in case that changes.
_CREDENTIAL = re.compile(r"[A-Za-z0-9]{20,64}")
# A login name; Twitch keeps them in lower case.
_LOGIN = re.compile(r"[A-Za-z0-9_]{1,25}")
_TWITCH_HOSTS = {"twitch.tv", "www.twitch.tv", "m.twitch.tv"}
_NUMERIC_ID = re.compile(r"[0-9]{1,20}")
_LABEL = re.compile(r"[A-Za-z]{1,64}")
MAX_SEARCH_CAP = 100
DEFAULT_SEARCH_CAP = 10

REQUESTS = curated_requests.RequestTable(
    table="tw_requests",
    kinds=("channel", "stream", "broadcast"),
    copied=("title", "channel_id", "channel_title", "thumbnail_url", "login", "labels", "category_id",
            "category_name"),
    parent=("channel_id", "channel"),
    max_pending=20,
    not_found=lambda: not_found("twitch.request.not_found", "That request no longer exists."),
    already_decided=lambda: ServiceError("twitch.request.already_decided", "That request was already answered.",
                                         status=409),
)


def _client(conn) -> helix.HelixClient:
    return helix.HelixClient(conn)


# ---- errors ----

def _helix_error(exc: helix.HelixError) -> ServiceError:
    if isinstance(exc, helix.NotConfigured):
        return ServiceError("twitch.not_set_up", "Paste the Client ID and secret first.", status=409)
    if isinstance(exc, helix.BadCredentials):
        return ServiceError("twitch.credentials.rejected",
                            "Twitch rejected the Client ID or secret. Check both in Twitch's developer console.",
                            status=400)
    if isinstance(exc, helix.RateLimited):
        at = datetime.fromtimestamp(exc.reset_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return ServiceError("twitch.rate_limited", "Twitch's rate limit is reached. Try again after {reset_at}.",
                            params={"reset_at": at}, status=503)
    return ServiceError("twitch.unreachable", "Couldn't reach Twitch. Try again in a minute.", status=502)


def _person(conn, user_id: int) -> sqlite3.Row:
    user = conn.execute("SELECT id, username, display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise not_found("twitch.person.not_found", "That person no longer exists.")
    return user


def _require_enabled(conn) -> None:
    if not registry.enabled(conn, KEY):
        raise ServiceError("twitch.disabled", "Turn on Twitch integration first.", status=409)


def _require_scope(access: AccessSelection) -> None:
    if not (access.is_global or access.is_scoped):
        raise ServiceError("twitch.access.required", "Choose who this is approved for.", field="access")


def _known_labels(conn, labels: list[str], field: str) -> list[str]:
    """The label ids, each one Twitch lists (tw_labels), sorted, no
    repeats."""
    known = {row[0] for row in conn.execute("SELECT label_id FROM tw_labels")}
    if not all(isinstance(label, str) and _LABEL.fullmatch(label) and label in known for label in labels):
        raise ServiceError("twitch.labels.unknown", "That isn't one of Twitch's labels.", field=field)
    return sorted(set(labels))


def _json_labels(text: str | None) -> list[str]:
    return sorted(stored_labels(text))


# ---- the day, for search caps ----

def today(conn) -> tuple[str, str]:
    """The household's date, and when it began as a stored UTC timestamp."""
    zone = household_tz(conn)
    local = datetime.now(zone).date()
    start = datetime.combine(local, time(0), zone).astimezone(timezone.utc)
    return local.isoformat(), start.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the view ----

def _access_map(conn) -> dict[str, AccessSelection]:
    root, key, users_t, groups_t, devices_t = SCOPE.tables("channel")
    ids: dict[str, dict[str, set[int]]] = defaultdict(lambda: {"user": set(), "group": set(), "device": set()})
    for table, axis, column in ((users_t, "user", "user_id"), (groups_t, "group", "group_id"),
                                (devices_t, "device", "device_id")):
        for row in conn.execute(f"SELECT {key}, {column} FROM {table}"):
            ids[row[0]][axis].add(row[1])
    return {
        row[key]: AccessSelection(bool(row["everyone"]), frozenset(ids[row[key]]["user"]),
                                  frozenset(ids[row[key]]["group"]), frozenset(ids[row[key]]["device"]))
        for row in conn.execute(f"SELECT {key}, everyone FROM {root}")
    }


def _people(conn) -> list[dict]:
    day, start = today(conn)
    # Who is switched on, whatever the household switch (the page shows
    # people only while it is on).
    on = {row["id"] for row in conn.execute(registry.get(KEY).people_sql)}
    # Each search once a day, as the cap counts them (search.py).
    searches = dict(conn.execute(
        "SELECT user_id, COUNT(DISTINCT lower(query)) FROM tw_searches WHERE ts >= ? GROUP BY user_id",
        (start,)).fetchall())
    labels: dict[int, list[str]] = defaultdict(list)
    for row in conn.execute("SELECT user_id, label_id FROM tw_user_labels ORDER BY label_id"):
        labels[row["user_id"]].append(row["label_id"])
    devices = PersonDevices(conn).by_user()
    people = []
    for u in conn.execute(
        "SELECT u.id, u.display_name, p.search_enabled, p.search_cap, p.search_bonus, p.search_bonus_day, "
        "p.user_id IS NOT NULL AS has_row FROM users u LEFT JOIN tw_people p ON p.user_id = u.id "
        "ORDER BY u.display_name COLLATE NOCASE"
    ):
        people.append({
            "id": u["id"],
            "display_name": u["display_name"],
            "enabled": u["id"] in on,
            "labels": labels[u["id"]],
            "search_enabled": bool(u["search_enabled"]),
            # None: "No cap".
            "search_cap": u["search_cap"] if u["has_row"] else DEFAULT_SEARCH_CAP,
            "searches_today": searches.get(u["id"], 0),
            "search_bonus_today": max(0, u["search_bonus"] or 0) if u["search_bonus_day"] == day else 0,
            "devices": devices[u["id"]],
        })
    return people


def _live_json(conn, channel_id: str) -> dict | None:
    state = LiveState.read(conn, channel_id)
    if state is None:
        return None
    return {
        "live": state.live, "title": state.title if state.live else None,
        "category_id": state.category_id, "category_name": state.category_name,
        "labels": sorted(state.labels) if state.live else [],
        # Streaming with no category: the category block list can't apply.
        "no_category": state.live and state.category_id is None,
        "checked_at": iso_utc(state.checked_at),
    }


def _flags(conn) -> tuple[dict[str, dict], int, int | None]:
    """Per channel: refused streams in the alert window, with the labels
    and categories involved. Returns (by channel, window days, threshold
    or None when the alert is off)."""
    alert = TwitchConfig(conn).alert()
    days = alert[1] if alert else TwitchConfig.ALERT_DAYS.default
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    found: dict[str, dict] = {}
    for row in conn.execute("SELECT * FROM tw_stream_flags WHERE last_seen_at >= ? ORDER BY first_seen_at",
                            (since,)):
        entry = found.setdefault(row["channel_id"], {"streams": 0, "labels": set(), "categories": {}})
        entry["streams"] += 1
        entry["labels"] |= set(_json_labels(row["labels"]))
        if row["category_id"]:
            entry["categories"][row["category_id"]] = row["category_name"] or row["category_id"]
    return found, days, alert[0] if alert else None


def _channels(conn) -> list[dict]:
    access = _access_map(conn)
    flags, days, threshold = _flags(conn)
    exceptions: dict[str, list[dict]] = defaultdict(list)
    for row in conn.execute(
        "SELECT e.channel_id, e.user_id, u.display_name, e.label_id FROM tw_label_exceptions e "
        "JOIN users u ON u.id = e.user_id ORDER BY u.display_name COLLATE NOCASE, e.label_id"
    ):
        people = exceptions[row["channel_id"]]
        if not people or people[-1]["user_id"] != row["user_id"]:
            people.append({"user_id": row["user_id"], "name": row["display_name"], "labels": []})
        people[-1]["labels"].append(row["label_id"])
    approved = dict(conn.execute(
        "SELECT b.channel_id, COUNT(*) FROM tw_broadcast_approvals a JOIN tw_broadcasts b ON b.video_id = a.video_id "
        "WHERE b.gone_since IS NULL GROUP BY b.channel_id").fetchall())
    channels = []
    for c in conn.execute("SELECT * FROM tw_channels ORDER BY display_name COLLATE NOCASE"):
        flag = flags.get(c["channel_id"])
        channels.append({
            "channel_id": c["channel_id"], "login": c["login"], "display_name": c["display_name"],
            "picture_url": c["picture_url"],
            "access": access.get(c["channel_id"], AccessSelection(False)).to_json(),
            "approved_broadcasts": approved.get(c["channel_id"], 0),
            "live": _live_json(conn, c["channel_id"]),
            "label_exceptions": exceptions[c["channel_id"]],
            "flags": None if flag is None else {
                "streams": flag["streams"], "days": days, "labels": sorted(flag["labels"]),
                "categories": sorted(flag["categories"].values()),
            },
            "alert": threshold is not None and flag is not None and flag["streams"] >= threshold,
        })
    return channels


def _requests(conn) -> list[dict]:
    # Imported here: broadcast_admin imports this module.
    from og_integrations.twitch import broadcast_admin
    declines = curated_requests.DeclineHistory(conn, REQUESTS)
    rows = curated_requests.parent_list(conn, REQUESTS)
    broadcasts = broadcast_admin.by_id(conn, [r["target_id"] for r in rows if r["kind"] == "broadcast"])
    return [
        {
            "id": r["id"], "kind": r["kind"], "target_id": r["target_id"], "title": r["title"],
            "channel_id": r["channel_id"], "channel_title": r["channel_title"],
            "thumbnail_url": r["thumbnail_url"],
            # The channel on twitch.tv, for the parent; None on a request
            # made before it was kept.
            "login": r["login"],
            # A stream request: what refused it.
            "labels": _json_labels(r["labels"]), "category_id": r["category_id"],
            "category_name": r["category_name"],
            "status": r["status"], "parent_note": r["parent_note"],
            "created_at": iso_utc(r["created_at"]), "decided_at": iso_utc(r["decided_at"]),
            "requester": {"user_id": r["user_id"], "device_id": r["device_id"],
                          "name": r["user_name"] or r["device_name"] or "?"},
            "previous": declines.for_request(r) if r["status"] == "pending" else None,
            # A stream request can be allowed only while that stream is on.
            "stream_live": r["kind"] == "stream" and _stream_on(conn, r["channel_id"], r["target_id"]),
            # A broadcast request: the broadcast as the parent's lists show
            # it (with its blocked-category warning); None once Twitch no
            # longer has it.
            "broadcast": broadcasts.get(r["target_id"]) if r["kind"] == "broadcast" else None,
            # Shared by past broadcasts asked for together: one card.
            "batch_id": r["batch_id"],
        }
        for r in rows
    ]


def _stream_on(conn, channel_id: str | None, stream_id: str) -> bool:
    state = LiveState.read(conn, channel_id) if channel_id else None
    return state is not None and state.live and state.stream_id == stream_id


def _exceptions(conn) -> list[dict]:
    """One-stream exceptions whose stream is still the channel's live one."""
    return [
        {
            "id": e["id"], "channel_id": e["channel_id"], "channel_title": e["display_name"],
            "stream_id": e["stream_id"], "stream_title": e["title"], "labels": _json_labels(e["labels"]),
            "category_id": e["category_id"],
            "category_name": e["category_name"] or e["category_id"],
            "who": e["user_name"] or e["device_name"] or "?", "created_at": iso_utc(e["created_at"]),
        }
        for e in conn.execute(
            # The category the request named: the stream may be in another by now.
            "SELECT e.*, c.display_name, l.title, r.category_name, "
            "u.display_name AS user_name, COALESCE(d.label, d.mac_address) AS device_name "
            "FROM tw_stream_exceptions e JOIN tw_live l ON l.channel_id = e.channel_id AND l.live = 1 "
            "AND l.stream_id = e.stream_id LEFT JOIN tw_channels c ON c.channel_id = e.channel_id "
            "LEFT JOIN tw_requests r ON r.id = e.request_id "
            "LEFT JOIN users u ON u.id = e.user_id LEFT JOIN devices d ON d.id = e.device_id "
            "ORDER BY e.created_at DESC"
        )
    ]


def view(conn) -> dict:
    settings = TwitchConfig(conn)
    return {
        "enabled": registry.enabled(conn, KEY),
        # Never the values: only whether they are there.
        "credentials_set": _client(conn).is_configured(),
        # {worked, at} of the last request sent with the pair in use, or None.
        "credentials_check": _credentials_check(conn),
        "watch_url": watch_origin.canonical_watch_origin(conn) + "/watch",
        "settings": {"alert_streams": settings.ALERT_STREAMS.read(conn), "alert_days": settings.ALERT_DAYS.read(conn)},
        "setting_limits": {
            "alert_streams": {"min": settings.ALERT_STREAMS.low, "max": settings.ALERT_STREAMS.high},
            "alert_days": {"min": settings.ALERT_DAYS.low, "max": settings.ALERT_DAYS.high},
        },
        "labels": [{"id": row["label_id"], "name": row["name"]}
                   for row in conn.execute("SELECT label_id, name FROM tw_labels ORDER BY name COLLATE NOCASE")],
        "people": _people(conn),
        "channels": _channels(conn),
        "requests": _requests(conn),
        "blocked": [
            {"kind": b["kind"], "target_id": b["target_id"], "title": b["title"], "created_at": iso_utc(b["created_at"])}
            for b in sorted(config.BLOCKED.entries(conn), key=lambda b: (b["kind"], b["title"].lower()))
        ],
        "exceptions": _exceptions(conn),
        "last_error": _last_error(conn),
        "categories": _categories(conn),
    }


def _categories(conn) -> list[dict]:
    """The categories that carry Twitch's entries, and whether each still
    blocks Twitch on the Watch page for switched-on people."""
    scope = CategoryScope(conn, registry.get(KEY))
    return [{"id": row["id"], "name": row["name"], "blocks": row["id"] not in scope.skipped()}
            for row in scope.categories()]


def _credentials_check(conn) -> dict | None:
    try:
        return helix.CREDENTIALS_CHECK.last(conn, *_client(conn).credentials())
    except helix.NotConfigured:
        return None


def _last_error(conn) -> dict | None:
    row = helix.CALLS.last_error(conn)
    if row is None:
        return None
    return {"ts": iso_utc(row["ts"]), "method": row["method"], "purpose": row["purpose"], "outcome": row["outcome"]}


def pending_request_count(conn) -> int:
    """Requests waiting for a parent; 0 while Twitch is off (the page
    shows only the setup card then)."""
    if not registry.enabled(conn, KEY):
        return 0
    return curated_requests.pending_count(conn, REQUESTS)


# ---- the Client ID and secret ----

def set_credentials(conn, client_id: str, secret: str) -> Notice:
    """Store a new Client ID and secret (a first one, or a replacement)
    and check them by asking Twitch for a token. Rejected ones are not
    kept: the previous pair, if any, is put back."""
    client_id, secret = client_id.strip(), secret.strip()
    if not _CREDENTIAL.fullmatch(client_id):
        raise ServiceError("twitch.credentials.bad_client_id", "That doesn't look like a Twitch Client ID.",
                           field="client_id")
    if not _CREDENTIAL.fullmatch(secret):
        raise ServiceError("twitch.credentials.bad_secret", "That doesn't look like a Twitch Client secret.",
                           field="client_secret")
    client = _client(conn)
    previous_id = db.get_setting(conn, config.CLIENT_ID_SETTING)
    previous_secret = stored_secrets.get_secret(conn, config.CLIENT_SECRET_SETTING)
    previous_check = helix.CREDENTIALS_CHECK.stored(conn)
    client.forget_token()
    try:
        stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, secret)
    except stored_secrets.StoredSecretError as exc:
        # Never stored readable instead (internal #176).
        log.error("the Twitch Client secret could not be encrypted: %s", type(exc).__name__)
        raise ServiceError(
            "twitch.credentials.cannot_store",
            "The secret can't be stored safely on this install right now, so it wasn't saved. "
            "The dashboard container's log says why.", status=500,
        ) from None
    db.set_setting(conn, config.CLIENT_ID_SETTING, client_id)
    try:
        client.token(purpose="setup")
    except helix.BadCredentials:
        if previous_id and previous_secret:
            db.set_setting(conn, config.CLIENT_ID_SETTING, previous_id)
            stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, previous_secret)
        else:
            conn.execute("DELETE FROM settings WHERE key IN (?, ?)",
                         (config.CLIENT_ID_SETTING, config.CLIENT_SECRET_SETTING))
        helix.CREDENTIALS_CHECK.restore(conn, previous_check)
        raise ServiceError("twitch.credentials.rejected",
                           "Twitch rejected the Client ID or secret. Check both in Twitch's developer console.",
                           field="client_secret") from None
    except helix.HelixError:
        return Notice("twitch.credentials.saved_unchecked",
                      "Saved. Twitch couldn't be reached to check them; use Test connection in a minute.",
                      level="warning")
    return Notice("twitch.credentials.saved", "Client ID and secret saved and checked.")


def check_connection(conn) -> Notice:
    """Ask Twitch for a new token with the stored pair."""
    client = _client(conn)
    if not client.is_configured():
        raise ServiceError("twitch.not_set_up", "Paste the Client ID and secret first.", status=409)
    client.forget_token(revoke=False)
    try:
        client.token(purpose="setup")
    except helix.HelixError as exc:
        raise _helix_error(exc) from None
    return Notice("twitch.credentials.ok", "Twitch accepted the Client ID and secret.")


def remove_credentials(conn) -> Notice:
    """Clear both and revoke the token. While Twitch is on, nothing plays
    until a new pair is pasted: the live state goes stale and every
    stream is refused."""
    _client(conn).forget_token()
    conn.execute("DELETE FROM settings WHERE key IN (?, ?)", (config.CLIENT_ID_SETTING, config.CLIENT_SECRET_SETTING))
    helix.CREDENTIALS_CHECK.restore(conn, None)
    if registry.enabled(conn, KEY):
        return Notice("twitch.credentials.removed_while_on",
                      "Client ID and secret removed. Twitch streams stop playing until new ones are pasted.",
                      level="warning")
    return Notice("twitch.credentials.removed", "Client ID and secret removed.")


# ---- settings ----

def update_settings(conn, alert_streams: int, alert_days: int) -> Notice:
    """The summarised alert: this many separate refused streams within
    this many days; 0 streams turns it off."""
    for name, value, bounds in (("alert_streams", alert_streams, TwitchConfig.ALERT_STREAMS),
                                ("alert_days", alert_days, TwitchConfig.ALERT_DAYS)):
        if not bounds.low <= value <= bounds.high:
            raise ServiceError("twitch.settings.out_of_range", "Must be between {min} and {max}.",
                               params={"min": bounds.low, "max": bounds.high}, field=name)
    with db.transaction(conn):
        db.set_setting(conn, config.ALERT_STREAMS_SETTING, str(alert_streams))
        db.set_setting(conn, config.ALERT_DAYS_SETTING, str(alert_days))
    return Notice("twitch.settings.saved", "Twitch settings saved.")


def set_categories(conn, unticked: set[int]) -> Notice:
    """Which categories stop blocking Twitch's own entries for switched-on
    people (common/integration_categories.py). Only categories that carry
    Twitch's entries can be unticked; any other id is refused."""
    scope = CategoryScope(conn, registry.get(KEY))
    carrying = {row["id"]: row["name"] for row in scope.categories()}
    if not unticked <= set(carrying):
        raise ServiceError("twitch.categories.unknown", "That category doesn't carry Twitch.", field="unticked")
    before = scope.skipped()
    with db.transaction(conn):
        scope.set_skipped(sorted(unticked))
        if before != frozenset(unticked):
            names = ", ".join(sorted((carrying[i] for i in unticked), key=str.lower)) or "none"
            system_events.log_event(conn, "integrations", "info",
                                    f"Categories not blocking Twitch on the Watch page set to {names} "
                                    f"by {admin_name(conn)}.")
    return chain(Notice("twitch.categories.saved", "Saved which categories block Twitch."), [apply_note(conn)])


# ---- the household switch and people ----

def set_enabled(conn, enabled: bool) -> Notice:
    """The household switch. On needs the Client ID and secret. Off
    stashes the player's domain row and drops the DNS rules, so nothing
    about Twitch differs from an install without it; approvals, label
    settings and who is switched on are kept."""
    if enabled and not _client(conn).is_configured():
        raise ServiceError("twitch.enable.needs_credentials", "Paste the Client ID and secret first.",
                           field="enabled", status=409)
    was = registry.enabled(conn, KEY)
    with db.transaction(conn):
        switch.set_enabled(conn, KEY, enabled)
        if was != enabled:
            system_events.log_event(conn, "integrations", "info",
                                    f"Twitch integration switched {'on' if enabled else 'off'} by {admin_name(conn)}.")
    if enabled:
        notice = Notice("twitch.enable.on", "Twitch integration is on. Switch it on for the people who should use it.")
    else:
        notice = Notice("twitch.enable.off",
                        "Twitch integration is off. Nothing about Twitch is changed for anyone; approvals are kept.")
    return chain(notice, [apply_note(conn)])


def update_person(conn, user_id: int, *, enabled: bool, search_enabled: bool, search_cap: int | None) -> Notice:
    """One person's switch and search settings. `search_cap` None is "No
    cap"."""
    user = _person(conn, user_id)
    if search_cap is not None and not 0 <= search_cap <= MAX_SEARCH_CAP:
        raise ServiceError("twitch.search_cap.out_of_range", "Must be between {min} and {max}.",
                           params={"min": 0, "max": MAX_SEARCH_CAP}, field="search_cap")
    _require_enabled(conn)
    was = registry.enabled_for_user(conn, KEY, user_id)
    with db.transaction(conn):
        switch.set_person(conn, KEY, user_id, enabled)
        conn.execute(
            "INSERT INTO tw_people (user_id, search_enabled, search_cap) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET search_enabled = excluded.search_enabled, "
            "search_cap = excluded.search_cap", (user_id, int(search_enabled), search_cap))
        if was != enabled:
            system_events.log_event(
                conn, "integrations", "info",
                f"Twitch integration switched {'on' if enabled else 'off'} for {user['username']} by {admin_name(conn)}.",
            )
    return chain(Notice("twitch.person.saved", "Saved Twitch settings for {name}.", {"name": user["display_name"]}),
                 [apply_note(conn)])


def set_person_labels(conn, user_id: int, labels: list[str]) -> Notice:
    """The mature labels a person may watch, on every channel. Every
    other label is refused, including ones Twitch adds later."""
    user = _person(conn, user_id)
    labels = _known_labels(conn, labels, "labels")
    before = {row[0] for row in conn.execute("SELECT label_id FROM tw_user_labels WHERE user_id = ?", (user_id,))}
    with db.transaction(conn):
        conn.execute("DELETE FROM tw_user_labels WHERE user_id = ?", (user_id,))
        conn.executemany("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, ?)",
                         [(user_id, label) for label in labels])
        if before != set(labels):
            system_events.log_event(
                conn, "integrations", "info",
                f"Twitch labels {user['username']} may watch set to {', '.join(labels) or 'none'} by {admin_name(conn)}.",
            )
    return Notice("twitch.labels.saved", "Saved the labels {name} may watch.", {"name": user["display_name"]})


def add_search_bonus(conn, user_id: int, extra: int) -> Notice:
    """More searches for today only, on top of the person's cap."""
    user = _person(conn, user_id)
    if not 1 <= extra <= MAX_SEARCH_CAP:
        raise ServiceError("twitch.search_bonus.out_of_range", "Must be between {min} and {max}.",
                           params={"min": 1, "max": MAX_SEARCH_CAP}, field="extra")
    day, _ = today(conn)
    row = conn.execute("SELECT search_bonus, search_bonus_day FROM tw_people WHERE user_id = ?", (user_id,)).fetchone()
    already = max(0, row["search_bonus"] or 0) if row is not None and row["search_bonus_day"] == day else 0
    total = min(MAX_SEARCH_CAP, already + extra)
    conn.execute(
        "INSERT INTO tw_people (user_id, search_bonus, search_bonus_day) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET search_bonus = excluded.search_bonus, "
        "search_bonus_day = excluded.search_bonus_day", (user_id, total, day))
    return Notice("twitch.search_bonus.added",
                  "{name} has {extra} more Twitch searches today ({total} extra in all).",
                  {"name": user["display_name"], "extra": total - already, "total": total})


# ---- approvals ----

def parse_channel(text: str) -> str | None:
    """A login name from what a parent pasted: the name, @name, or a
    twitch.tv link to the channel."""
    text = (text or "").strip()
    if "/" in text:
        try:
            parts = urlsplit(text if "://" in text else "https://" + text)
        except ValueError:
            return None
        if parts.scheme not in ("http", "https") or (parts.hostname or "") not in _TWITCH_HOSTS:
            return None
        text = parts.path.strip("/").split("/")[0] if parts.path.strip("/") else ""
    text = text.removeprefix("@")
    return text.lower() if _LOGIN.fullmatch(text) else None


def _lookup(conn, **query: str) -> dict | None:
    """One channel from Get Users, by login or id; None if Twitch has none."""
    try:
        answer = _client(conn).get("users", query, purpose="approval")
    except helix.HelixError as exc:
        raise _helix_error(exc) from None
    for user in answer.get("data") or []:
        if isinstance(user, dict) and isinstance(user.get("id"), str) and isinstance(user.get("login"), str):
            return {"channel_id": user["id"], "login": user["login"],
                    "display_name": user.get("display_name") or user["login"],
                    "picture_url": pictures.checked(user.get("profile_image_url"))}
    return None


def _refuse_blocked(conn, channel_id: str, title: str) -> None:
    if config.BLOCKED.has(conn, "channel", channel_id):
        raise ServiceError("twitch.blocked.unblock_first", "{title} is on the block list. Unblock it first.",
                           params={"title": title}, status=409)


def _apply_access(conn, channel_id: str, access: AccessSelection) -> None:
    """Replace a channel's approval scope (inside a transaction). The
    people it newly reaches are told on their Watch page."""
    root, key, users_t, groups_t, devices_t = SCOPE.tables("channel")
    poll = LivePoll(conn)
    before = poll.audience(channel_id)
    conn.execute(f"UPDATE {root} SET everyone = ? WHERE {key} = ?", (int(access.is_global), channel_id))
    for table, column, ids, parent in ((users_t, "user_id", access.user_ids, "users"),
                                       (groups_t, "group_id", access.group_ids, "groups"),
                                       (devices_t, "device_id", access.device_ids, "devices")):
        conn.execute(f"DELETE FROM {table} WHERE {key} = ?", (channel_id,))
        valid = {r[0] for r in conn.execute(f"SELECT id FROM {parent}")} & set(ids)
        conn.executemany(f"INSERT INTO {table} ({key}, {column}) VALUES (?, ?)",
                         [(channel_id, i) for i in sorted(valid)])
    newly = poll.audience(channel_id) - before
    if newly:
        item = conn.execute("SELECT display_name, picture_url FROM tw_channels WHERE channel_id = ?",
                            (channel_id,)).fetchone()
        IntegrationNews.record(conn, KEY, newly, "channel", channel_id, item["display_name"], item["picture_url"])


def _approve(conn, info: dict, access: AccessSelection) -> Notice:
    """Approve a looked-up channel for `access`, keeping everyone who
    already has it."""
    _refuse_blocked(conn, info["channel_id"], info["display_name"])
    now = db.now_iso()
    with db.transaction(conn):
        existing = _access_map(conn).get(info["channel_id"])
        conn.execute(
            "INSERT INTO tw_channels (channel_id, login, display_name, picture_url, approved_at, refreshed_at) "
            "VALUES (:channel_id, :login, :display_name, :picture_url, :now, :now) ON CONFLICT(channel_id) DO UPDATE "
            "SET login = excluded.login, display_name = excluded.display_name, picture_url = excluded.picture_url, "
            "refreshed_at = excluded.refreshed_at", {**info, "now": now})
        merged = access if existing is None else existing.merged_with(access)
        _apply_access(conn, info["channel_id"], merged)
    kept = []
    if existing is not None and existing.is_global:
        kept.append(Notice("twitch.approval.still_everyone", " It was already approved for everyone, and still is."))
    elif existing is not None and merged != access:
        kept.append(Notice("twitch.approval.kept", " Everyone who already had it approved keeps it."))
    return chain(Notice("twitch.channel.approved",
                        "Approved {title}. It shows on the Watch page while it's live; OptiGate checks within a "
                        "minute.", {"title": info["display_name"]}), kept)


def add_channel(conn, text: str, access: AccessSelection) -> Notice:
    login = parse_channel(text)
    if login is None:
        raise ServiceError("twitch.channel.bad_input", "Paste a channel name or a twitch.tv link.", field="channel")
    _require_scope(access)
    info = _lookup(conn, login=login)
    if info is None:
        raise ServiceError("twitch.channel.not_found", "Twitch has no channel by that name.", field="channel")
    return _approve(conn, info, access)


def _channel(conn, channel_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM tw_channels WHERE channel_id = ?", (channel_id,)).fetchone()
    if row is None:
        raise not_found("twitch.channel.gone", "That's no longer approved.")
    return row


def set_channel_access(conn, channel_id: str, access: AccessSelection) -> Notice:
    _require_scope(access)
    row = _channel(conn, channel_id)
    with db.transaction(conn):
        _apply_access(conn, channel_id, access)
    return Notice("twitch.access.saved", "Saved who {title} is approved for.", {"title": row["display_name"]})


def remove_channel(conn, channel_id: str) -> Notice:
    """Its approvals, standing exceptions and live state go with it."""
    row = _channel(conn, channel_id)
    conn.execute("DELETE FROM tw_channels WHERE channel_id = ?", (channel_id,))
    return Notice("twitch.channel.removed", "Removed {title}. It stops playing right away.",
                  {"title": row["display_name"]})


def set_label_exceptions(conn, channel_id: str, user_id: int, labels: list[str]) -> Notice:
    """The standing exception: the labels one person may watch on this
    approved channel although they are refused them elsewhere. It names
    labels, so lifting one never lifts another; an empty list removes it."""
    row = _channel(conn, channel_id)
    user = _person(conn, user_id)
    labels = _known_labels(conn, labels, "labels")
    now = db.now_iso()
    with db.transaction(conn):
        conn.execute("DELETE FROM tw_label_exceptions WHERE user_id = ? AND channel_id = ?", (user_id, channel_id))
        conn.executemany(
            "INSERT INTO tw_label_exceptions (user_id, channel_id, label_id, created_at) VALUES (?, ?, ?, ?)",
            [(user_id, channel_id, label, now) for label in labels])
        system_events.log_event(
            conn, "integrations", "info",
            f"Twitch standing exception for {user['username']} on {row['display_name']} set to "
            f"{', '.join(labels) or 'none'} by {admin_name(conn)}.",
        )
    if not labels:
        return Notice("twitch.exception.removed", "{name} has no exception on {title} any more.",
                      {"name": user["display_name"], "title": row["display_name"]})
    return Notice("twitch.exception.saved", "Saved {name}'s exception on {title}.",
                  {"name": user["display_name"], "title": row["display_name"]})


# ---- the block list ----

def _channel_name(conn, channel_id: str) -> str | None:
    """A channel's name from OptiGate's own tables (no Twitch lookup)."""
    row = conn.execute(
        "SELECT display_name FROM tw_channels WHERE channel_id = :c "
        "UNION ALL SELECT channel_title FROM tw_requests WHERE channel_id = :c AND channel_title IS NOT NULL "
        "LIMIT 1", {"c": channel_id}).fetchone()
    return None if row is None else row[0]


def block_channel(conn, *, text: str = "", channel_id: str = "") -> Notice:
    """Put a channel on the household block list, by what a parent pasted
    or by its id (from a request). Its approvals go, and requests still
    waiting for it, or for one of its streams, are declined. A known id
    is blocked even when Twitch can't be reached: blocking must not
    depend on the API."""
    if channel_id:
        if not _NUMERIC_ID.fullmatch(channel_id):
            raise ServiceError("twitch.channel.bad_input", "Paste a channel name or a twitch.tv link.",
                               field="channel")
        title = _channel_name(conn, channel_id)
        if title is None:
            try:
                info = _lookup(conn, id=channel_id)
            except ServiceError:
                info = None
            title = info["display_name"] if info else channel_id
    else:
        login = parse_channel(text)
        if login is None:
            raise ServiceError("twitch.channel.bad_input", "Paste a channel name or a twitch.tv link.",
                               field="channel")
        known = conn.execute("SELECT channel_id, display_name FROM tw_channels WHERE lower(login) = ?",
                             (login,)).fetchone()
        info = dict(known) if known else _lookup(conn, login=login)
        if info is None:
            raise ServiceError("twitch.channel.not_found", "Twitch has no channel by that name.", field="channel")
        channel_id, title = info["channel_id"], info["display_name"]
    now = db.now_iso()
    with db.transaction(conn):
        config.BLOCKED.add(conn, "channel", channel_id, title, None, None, now)
        conn.execute("DELETE FROM tw_channels WHERE channel_id = ?", (channel_id,))
        curated_requests.decline_for_block(conn, REQUESTS, "channel", channel_id, now)
    return Notice("twitch.blocked.channel_added", "Blocked {title}. It can't be played or asked for.",
                  {"title": title})


def search_categories(conn, query: str) -> dict:
    """Twitch's categories matching `query`, for adding to the block list.
    Nothing typed: no results, and nothing asked."""
    query = (query or "").strip()
    if not query:
        return {"categories": []}
    if len(query) > 100:
        raise ServiceError("twitch.category.bad_query", "Type part of a category's name.", field="q")
    try:
        answer = _client(conn).get("search/categories", {"query": query, "first": 20}, purpose="approval")
    except helix.HelixError as exc:
        raise _helix_error(exc) from None
    blocked = config.BLOCKED.ids(conn, "category")
    return {"categories": [
        {"id": item["id"], "name": item.get("name") or item["id"], "blocked": item["id"] in blocked}
        for item in answer.get("data") or []
        if isinstance(item, dict) and isinstance(item.get("id"), str) and _NUMERIC_ID.fullmatch(item["id"])
    ]}


def block_category(conn, category_id: str, name: str) -> Notice:
    """Household-wide: a stream in this category plays for nobody, unless
    a one-stream exception names it. The name is Twitch's when it can be
    read, else what the search showed."""
    if not _NUMERIC_ID.fullmatch(category_id or ""):
        raise ServiceError("twitch.category.bad_id", "That isn't a Twitch category.", field="category_id")
    title = name.strip()[:200] or category_id
    try:
        answer = _client(conn).get("games", {"id": category_id}, purpose="approval")
        for item in answer.get("data") or []:
            if isinstance(item, dict) and item.get("id") == category_id and item.get("name"):
                title = str(item["name"])[:200]
    except helix.HelixError:
        pass
    config.BLOCKED.add(conn, "category", category_id, title, None, None, db.now_iso())
    return Notice("twitch.blocked.category_added",
                  "Blocked the category {title}. Streams in it don't play for anyone.", {"title": title})


def unblock(conn, kind: str, target_id: str) -> Notice:
    title = config.BLOCKED.title(conn, kind, target_id)
    if title is None:
        raise not_found("twitch.blocked.not_found", "That's no longer on the block list.")
    config.BLOCKED.remove(conn, kind, target_id)
    if kind == "channel":
        return Notice("twitch.blocked.channel_removed",
                      "Unblocked {title}. It isn't approved for anyone; approve it if it should play.",
                      {"title": title})
    return Notice("twitch.blocked.category_removed", "Unblocked the category {title}.", {"title": title})


# ---- requests and one-stream exceptions ----

def decide_request(conn, request_id: int, action: str, *, note: str = "",
                   access: AccessSelection | None = None, confirm_blocked: bool = False) -> Notice:
    """A parent's answer. A channel request: approve the channel (for the
    asker, unless `access` says otherwise) or decline. A stream request:
    allow this one stream, while it is still on, or decline. A broadcast
    request: approve the broadcast, for everyone who has its channel, as
    the parent's lists do (asking first about a blocked category), or
    decline."""
    request = curated_requests.open_request(conn, REQUESTS, request_id)
    if action == "decline":
        curated_requests.answer(conn, REQUESTS, request_id, "declined", note)
        return Notice("twitch.request.declined", "Declined {title}.", {"title": request["title"]})
    if action == "approve_channel" and request["kind"] == "channel":
        info = _lookup(conn, id=request["target_id"])
        if info is None:
            raise ServiceError("twitch.channel.not_found", "Twitch has no channel by that name.")
        result = _approve(conn, info, access if access is not None else curated_requests.requester_scope(request))
        curated_requests.answer(conn, REQUESTS, request_id, "approved", note)
        IntegrationNews.add_note(conn, KEY, request["user_id"], "channel", info["channel_id"], note)
        return result
    if action == "allow_stream" and request["kind"] == "stream":
        return _allow_stream(conn, request, note)
    if action == "approve_broadcast" and request["kind"] == "broadcast":
        # Imported here: broadcast_admin imports this module.
        from og_integrations.twitch import broadcast_admin
        # Answers every request waiting for it, this one with the note,
        # in the approval's transaction.
        return broadcast_admin.approve(conn, [request["target_id"]], confirm_blocked=confirm_blocked,
                                       answering=broadcast_admin.Answering((request_id,), note))
    raise ServiceError("twitch.request.bad_action", "That isn't a way to answer this request.", field="action")


def _allow_stream(conn, request: sqlite3.Row, note: str) -> Notice:
    """A one-stream exception for exactly the labels and category the
    request was refused for. It ends with the stream, or as soon as the
    stream carries something it doesn't name (decision.py)."""
    channel_id, stream_id = request["channel_id"], request["target_id"]
    if not _stream_on(conn, channel_id, stream_id):
        raise ServiceError("twitch.request.stream_ended", "This stream has ended. There's nothing to allow.",
                           status=409)
    if conn.execute("SELECT 1 FROM tw_channels WHERE channel_id = ?", (channel_id,)).fetchone() is None:
        raise ServiceError("twitch.request.channel_not_approved",
                           "{title} isn't approved any more, so an exception wouldn't let it play.",
                           params={"title": request["channel_title"] or channel_id}, status=409)
    labels = _json_labels(request["labels"])
    with db.transaction(conn):
        conn.execute(
            "INSERT INTO tw_stream_exceptions (user_id, device_id, channel_id, stream_id, labels, category_id, "
            "request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (request["user_id"], request["device_id"], channel_id, stream_id, json.dumps(labels),
             request["category_id"], request["id"], db.now_iso()))
        curated_requests.answer(conn, REQUESTS, request["id"], "approved", note)
        lifted = ", ".join(labels + ([f"category {request['category_name'] or request['category_id']}"]
                                     if request["category_id"] else []))
        system_events.log_event(
            conn, "integrations", "info",
            f"Twitch one-stream exception on {request['channel_title'] or channel_id} ({lifted or 'nothing'}) "
            f"granted by {admin_name(conn)}.",
        )
    return Notice("twitch.request.stream_allowed", "Allowed this stream of {title}. It ends when the stream ends.",
                  {"title": request["channel_title"] or channel_id})


def withdraw_exception(conn, exception_id: int) -> Notice:
    row = conn.execute(
        "SELECT e.id, COALESCE(c.display_name, e.channel_id) AS title FROM tw_stream_exceptions e "
        "LEFT JOIN tw_channels c ON c.channel_id = e.channel_id WHERE e.id = ?", (exception_id,)).fetchone()
    if row is None:
        raise not_found("twitch.exception.not_found", "That exception has already ended.")
    with db.transaction(conn):
        conn.execute("DELETE FROM tw_stream_exceptions WHERE id = ?", (exception_id,))
        system_events.log_event(conn, "integrations", "info",
                                f"Twitch one-stream exception on {row['title']} withdrawn by {admin_name(conn)}.")
    return Notice("twitch.exception.withdrawn", "Withdrew the exception on {title}.", {"title": row["title"]})
