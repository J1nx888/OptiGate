#!/usr/bin/env python3
"""The list of integrations and their on/off state (internal #172,
the internal design notes).

One place that knows which integrations exist, whether each is switched
on for the household, and whether it is on for a given person. The
proxy, the controller and the dashboard ask here; they no longer each
know how YouTube stores its switch. The kids' Home screen draws its
service tiles from tiles_for_user() (the internal design notes).

Where the state is stored:

- YouTube: the household switch is the setting `yt_enabled`; a person is
  switched on when users.youtube_stage is 'curated' (common/yt_policy.py).
- Crunchyroll: the setting `crunchyroll_enabled`; a person is switched on
  by a row in integration_people. common/integration_switch.py changes
  both, and creates or stashes the integration's domain rows.

The entries are data and SQL only. This module imports no integration's
own module, so each of those can import this one. Stdlib only: it is
copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from urllib.parse import quote

import db

# Tile content types (the internal design notes, "Service tiles").
CONTENT_TYPES = ("video", "streaming", "live", "chat", "games", "learning")

# Where a person's tile leads: the Watch page on this install, or the
# service's own site.
TILE_WATCH_PAGE = "watch_page"
TILE_SITE = "site"

YOUTUBE = "youtube"
CRUNCHYROLL = "crunchyroll"


@dataclass(frozen=True)
class Integration:
    key: str
    name: str
    content_type: str
    # The setting that holds the household switch ("1" = on).
    enabled_setting: str
    # A query returning a row when the integration is on for one person.
    # Takes the user's id.
    person_sql: str
    # A query returning the ids of every person it is on for.
    people_sql: str
    tile_kind: str
    # The service's own address, for TILE_SITE.
    site_url: str | None
    # The integration's page in the admin interface, under /app/.
    admin_path: str
    # Where a "New for you" entry leads, by kind (internal #224): a URL with
    # {id} for the approved thing's id.
    item_links: tuple[tuple[str, str], ...] = ()
    # Where an admin opens an approved thing on the service itself, by
    # kind (internal #228): a URL with {id}, as item_links.
    admin_links: tuple[tuple[str, str], ...] = ()
    # The https hosts its pictures may come from; any other picture is
    # dropped, and the Kids Dashboard's CSP allows exactly these.
    image_hosts: tuple[str, ...] = ()
    # What the Kids Dashboard lists as approved for a person, by kind
    # (internal #226). Each needs a source in dashboard/services/approved_lists.py.
    approved_kinds: tuple[str, ...] = ()

    def item_url(self, kind: str, target_id: str) -> str | None:
        template = dict(self.item_links).get(kind)

        return template.format(id=quote(target_id, safe="")) if template else None


_REGISTRY: tuple[Integration, ...] = (
    Integration(
        key=YOUTUBE,
        name="YouTube",
        content_type="video",
        enabled_setting="yt_enabled",  # yt_policy.ENABLED_SETTING
        person_sql="SELECT 1 FROM users WHERE id = ? AND youtube_stage = 'curated'",
        people_sql="SELECT id FROM users WHERE youtube_stage = 'curated'",
        tile_kind=TILE_WATCH_PAGE,
        site_url=None,
        admin_path="integrations/youtube",
        item_links=(("channel", "/watch#channel={id}"), ("video", "/watch#video={id}")),
        admin_links=(
            ("channel", "https://www.youtube.com/channel/{id}"),
            ("video", "https://www.youtube.com/watch?v={id}"),
        ),
        image_hosts=("i.ytimg.com", "yt3.ggpht.com"),
        approved_kinds=("channel", "video"),
    ),
    Integration(
        key=CRUNCHYROLL,
        name="Crunchyroll",
        content_type="streaming",
        enabled_setting="crunchyroll_enabled",
        person_sql="SELECT 1 FROM integration_people WHERE integration = 'crunchyroll' AND user_id = ?",
        people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'crunchyroll'",
        tile_kind=TILE_SITE,
        site_url="https://www.crunchyroll.com/",
        admin_path="integrations/crunchyroll",
        item_links=(("show", "https://www.crunchyroll.com/series/{id}"),),
        admin_links=(("show", "https://www.crunchyroll.com/series/{id}"),),
        approved_kinds=("show",),
    ),
)
_BY_KEY = {entry.key: entry for entry in _REGISTRY}


def all_integrations() -> tuple[Integration, ...]:
    return _REGISTRY


def get(key: str) -> Integration:
    """The entry for `key`. An unknown key is a programming error: raises
    KeyError, never "off"."""
    return _BY_KEY[key]


def enabled(conn: sqlite3.Connection, key: str) -> bool:
    """The household switch. Off means the integration has no effect on
    anything, whatever else is stored. Read fresh, so a change applies to
    the very next request."""
    return db.get_setting(conn, get(key).enabled_setting) == "1"


def enabled_for_user(conn: sqlite3.Connection, key: str, user_id: int | None) -> bool:
    """On for the household and for this person. Nobody (None) is never
    switched on."""
    if user_id is None or not enabled(conn, key):
        return False
    return conn.execute(get(key).person_sql, (user_id,)).fetchone() is not None


def people_switched_on(conn: sqlite3.Connection, key: str) -> list[int]:
    """Ids of the people the integration is on for; none while the
    household switch is off."""
    if not enabled(conn, key):
        return []
    return sorted(row["id"] for row in conn.execute(get(key).people_sql))


def image_hosts() -> tuple[str, ...]:
    """Every host any integration's pictures may come from."""
    return tuple(sorted({host for entry in _REGISTRY for host in entry.image_hosts}))


def admin_links() -> dict[str, dict[str, str]]:
    """Every integration's admin link templates, by key and kind. The admin
    interface fills in the id, percent-encoded."""
    return {entry.key: dict(entry.admin_links) for entry in _REGISTRY}


def tiles_for_user(conn: sqlite3.Connection, user_id: int | None) -> list[dict]:
    """One entry per integration that is on for this person, in registry
    order: what a service tile needs (id, name, content type and where it
    leads). The caller turns TILE_WATCH_PAGE into this install's Watch
    address."""
    return [
        {
            "key": entry.key,
            "name": entry.name,
            "content_type": entry.content_type,
            "tile_kind": entry.tile_kind,
            "site_url": entry.site_url,
        }
        for entry in _REGISTRY
        if enabled_for_user(conn, entry.key, user_id)
    ]
