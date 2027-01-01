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
own module, so each of those can import this one. An integration in its
own folder (common/integration_folders.py) brings its entry in its
registry.py; those follow the built-in ones, by folder name. Stdlib only: it is
copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from urllib.parse import quote

import db
import integration_folders

# Where a person's tile leads: the Watch page on this install, or the
# service's own site.
TILE_WATCH_PAGE = "watch_page"
TILE_SITE = "site"

YOUTUBE = "youtube"
CRUNCHYROLL = "crunchyroll"


@dataclass(frozen=True)
class Embed:
    """The network facts of an integration watched through its embedded
    player on the Watch page. The proxy decrypts the player's host only,
    and only while the integration is on and someone is switched on
    (integration_switch.sync_embed_domain()); a switched-on person's
    devices are denied the service's own sites at DNS."""
    # The embedded player's host name, the only one of the service that
    # OptiGate decrypts; authz_helper routes requests to it by this name.
    host: str
    # Its `domains` row: the escaped pattern and the note shown with it.
    domain_pattern: str
    domain_note: str
    # Exact host names denied at DNS for a switched-on person's devices.
    # Never a wildcard.
    site_hosts: tuple[str, ...]
    # The hosts whose block by the household's own rules (a category, an
    # active schedule, the Domains page) means the service is blocked for
    # a device right now, in the order that names the cause best
    # (site_policy.SitePolicy.first_block()). The Watch page is blocked
    # too, and the player's host is denied at DNS.
    blocking_hosts: tuple[str, ...]
    # The proxy must decrypt the player's host to check each request; a
    # device it can't decrypt for is denied the player at DNS.
    needs_bump: bool = True
    # A device the Watch page may play on gets an address-lookup allow
    # rule for the player's host, so the DNS server's safe search doesn't
    # rewrite it (YouTube: Restricted Mode refuses approved videos).
    safe_search_exempt: bool = False
    # The service's own domains: a category entry for one of them, or for
    # a name under one, is the service's portion of that category, which
    # a parent can stop a broad category from blocking for switched-on
    # people (common/integration_categories.py). Empty: no such choice.
    owned_domains: tuple[str, ...] = ()
    # What the Watch page's player needs resolved, each with the names
    # under it, when an unticked category is a large one that yields to a
    # bypass (dns_rules.CategoryScopeBypassRules): never one of `site_hosts`.
    playback_hosts: tuple[str, ...] = ()
    # The setting holding the unticked categories' ids (a JSON list).
    category_skips_setting: str | None = None

    def dns_deny_hosts(self, bump_ok: bool, blocked_now: bool = False) -> tuple[str, ...]:
        """The host names DNS denies a device of a switched-on person:
        the service's sites, always; the player's host too when the proxy
        can't check it on this device or the service is blocked for it
        right now. Every DNS engine asks here."""
        if (self.needs_bump and not bump_ok) or blocked_now:
            return self.site_hosts + (self.host,)
        return self.site_hosts


@dataclass(frozen=True)
class Site:
    """The network facts of an integration used on the service's own
    website, whose host the proxy decrypts so the integration's check can
    decide individual requests there. Like a player's host, it is
    decrypted only while the integration is on and someone is switched on
    (integration_switch.sync_embed_domain()), and the integration's own
    check decides every request to it (authz_helper's _HOST_DECISIONS)."""
    # The site's host name, the one OptiGate decrypts; authz_helper routes
    # requests to it by this name.
    host: str
    # Its `domains` row: the escaped pattern and the note shown with it.
    domain_pattern: str
    domain_note: str
    # Other hosts serving what the check decides (the service's sites for
    # other countries, or where its app gets the same content unchecked):
    # exact lower-case names denied at DNS on every device of a switched-on
    # person. Never a host the site itself needs.
    denied_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in self.denied_hosts:
            if name == self.host or name.endswith(f".{self.host}"):
                raise ValueError(f"{self.host!r}: the site itself can't be a denied host: {name!r}")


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
    # (internal #226). Each needs a source in dashboard/services/approved_lists.py
    # or the folder's approved_list.py.
    approved_kinds: tuple[str, ...] = ()
    # Watched through an embedded player on the Watch page: its network
    # facts. None for an integration used on the service's own site.
    embed: Embed | None = None
    # Used on the service's own site, whose host OptiGate decrypts and
    # the integration's own check decides: its network facts. Never set
    # together with `embed`.
    site: Site | None = None

    def __post_init__(self) -> None:
        if self.embed is not None and self.site is not None:
            raise ValueError(f"{self.key!r}: an integration has an embedded player or a site, not both")

    @property
    def decrypted(self) -> Embed | Site | None:
        """The one host of the service OptiGate decrypts for it, with its
        domains row: its player's or its site's. None when it has neither."""
        return self.embed or self.site

    def item_url(self, kind: str, target_id: str) -> str | None:
        template = dict(self.item_links).get(kind)

        return template.format(id=quote(target_id, safe="")) if template else None


_BUILT_IN: tuple[Integration, ...] = (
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
        # "live": a channel's live streams turned on (internal #310).
        item_links=(("channel", "/watch#channel={id}"), ("video", "/watch#video={id}"),
                    ("live", "/watch#channel={id}")),
        admin_links=(
            ("channel", "https://www.youtube.com/channel/{id}"),
            ("video", "https://www.youtube.com/watch?v={id}"),
        ),
        image_hosts=("i.ytimg.com", "yt3.ggpht.com"),
        approved_kinds=("channel", "video"),
        embed=Embed(
            host="www.youtube-nocookie.com",
            domain_pattern=r"www\.youtube-nocookie\.com",
            domain_note=(
                "YouTube's embedded player: the only YouTube host OptiGate decrypts, so the "
                "Watch page can check each video (Integrations > YouTube)."
            ),
            # Never a YouTube Kids host: the YouTube Kids app uses
            # s.youtube.com (design finding 17), and the integration must
            # only ever affect YouTube itself. The last three play any
            # video without the integration's check (internal #823).
            site_hosts=("youtube.com", "www.youtube.com", "m.youtube.com",
                        "music.youtube.com", "youtube.googleapis.com", "www.youtubeeducation.com"),
            blocking_hosts=("www.youtube.com", "www.youtube-nocookie.com"),
            safe_search_exempt=True,
            # A category can carry YouTube (the YouTube blocked service, a
            # broad Entertainment list); a parent can untick it on
            # Integrations > YouTube. The Watch page's player needs the
            # nocookie player, the video streams, thumbnails and avatars
            # (design finding 8); youtube.com must be here too, or a category
            # listing it would still count as blocking the Watch page
            # (blocking_hosts). Never a YouTube Kids domain.
            owned_domains=("youtube.com", "youtube-nocookie.com", "googlevideo.com", "ytimg.com", "ggpht.com"),
            playback_hosts=("www.youtube-nocookie.com", "googlevideo.com", "ytimg.com", "ggpht.com"),
            category_skips_setting="yt_category_skips",
        ),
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


def _with_folders(built_in: tuple[Integration, ...]) -> tuple[Integration, ...]:
    """The built-in entries, then each integration folder's. A folder's
    entry must carry its folder's name as key, and no key may repeat."""
    entries = list(built_in)
    for name, module in integration_folders.FOLDERS.modules("registry"):
        entry = module.INTEGRATION
        if entry.key != name:
            raise ValueError(f"integrations/{name}/registry.py: the key must be {name!r}, not {entry.key!r}")
        if any(known.key == name for known in entries):
            raise ValueError(f"integrations/{name}: an integration with key {name!r} already exists")
        entries.append(entry)
    return tuple(entries)


_REGISTRY = _with_folders(_BUILT_IN)
_BY_KEY = {entry.key: entry for entry in _REGISTRY}


def all_integrations() -> tuple[Integration, ...]:
    return _REGISTRY


def get(key: str) -> Integration:
    """The entry for `key`. An unknown key is a programming error: raises
    KeyError, never "off"."""
    return _BY_KEY[key]


def embedded() -> tuple[Integration, ...]:
    """The integrations watched through an embedded player, in registry
    order."""
    return tuple(entry for entry in _REGISTRY if entry.embed is not None)


def with_site() -> tuple[Integration, ...]:
    """The integrations used on the service's own website (Site), in
    registry order."""
    return tuple(entry for entry in _REGISTRY if entry.site is not None)


def by_embed_host(host: str) -> Integration | None:
    """The integration whose embedded player is served from `host`, or
    None."""
    host = host.lower().rstrip(".")
    return next((entry for entry in embedded() if entry.embed.host == host), None)


def decrypting() -> tuple[Integration, ...]:
    """The integrations with a host OptiGate decrypts for them (a player's
    or a site's), in registry order. Each has its own check in the proxy."""
    return tuple(entry for entry in _REGISTRY if entry.decrypted is not None)


def by_decrypted_host(host: str) -> Integration | None:
    """The integration whose player or site is served from `host`, or
    None. The proxy routes that host's requests to its check."""
    host = host.lower().rstrip(".")
    return next((entry for entry in decrypting() if entry.decrypted.host == host), None)


def by_domain_pattern(pattern: str | None) -> Integration | None:
    """The integration whose decrypted host's `domains` row has `pattern`,
    or None. A row's pattern also matches the host's subdomains, so a
    request is routed by the row it matched, not only by its exact host."""
    return next((entry for entry in decrypting() if entry.decrypted.domain_pattern == pattern), None)


def decrypted_patterns() -> frozenset[str]:
    """The `domains` patterns of every integration's decrypted host: rows
    the switch keeps in step, never an admin's own."""
    return frozenset(entry.decrypted.domain_pattern for entry in decrypting())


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
