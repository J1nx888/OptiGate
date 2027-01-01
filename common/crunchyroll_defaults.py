#!/usr/bin/env python3
"""What the Crunchyroll integration puts in the domain table while it is
switched on (internal #172): its own bump-mode domain, the support sites its
pages need, and its path rules.

These lists were in defaults/seed_defaults.py, which seeded them on every
proxy start whether the household used Crunchyroll or not. They are data
only; common/integration_switch.py creates the rows when the integration
is switched on and stashes them when it is switched off. Stdlib only.
"""
from __future__ import annotations

DOMAIN_PATTERN = r"crunchyroll\.com"
# The addresses people watch it at.
SITE_HOSTS = ("crunchyroll.com", "www.crunchyroll.com")
DOMAIN_NOTE = "Crunchyroll -- shows approved per-user"
# The setting that records which CRUNCHYROLL_PATHS items this install has
# been given, so a rule the admin deleted is not added again (internal #63).
SEEDED_PATHS_SETTING = "seeded_crunchyroll_paths"

# Infrastructure Crunchyroll's site depends on -- global, splice mode (never
# decrypted, just a host-level pass-through once allowed).
#
# The five Google-owned domains (google.com, gstatic.com, googleapis.com,
# googleusercontent.com, googletagmanager.com) that used to be seeded here
# were removed 2026-09-19: live-tested on production by removing the rows
# and confirming Crunchyroll still works. They were redundant anyway -- an
# unconfigured domain already defaults to splice/allow at both the DNS
# tier and Squid's own handle_splice() (see sni_helper.py's `domain is
# None` branch), so an explicit is_global splice row for them changed
# nothing in practice, while unconditionally exempting all five from any
# category-level or per-user restriction for the whole household -- see
# the internal development log's "Google.com is in the crunchyroll domain sections" entry.
GLOBAL_SPLICE_DOMAINS = [
    ("ctfassets\\.net", "Crunchyroll CMS assets"),
    ("vimeo\\.com", "Video embeds"),
    ("segment\\.com", "Analytics"),
    ("braze\\.com", "Notifications"),
    ("akamaized\\.net", "CDN"),
    ("auth0\\.com", "Single sign-on"),
    ("firebaseapp\\.com", "Single sign-on"),
    ("ipify\\.org", "Geolocation"),
    ("ipapi\\.co", "Geolocation"),
    ("iplocate\\.io", "Geolocation"),
    ("ipinfo\\.io", "Geolocation"),
    ("bitmovin\\.com", "Video player"),
    ("litix\\.io", "Video player telemetry"),
    ("cookielaw\\.org", "Cookie consent"),
    ("ketchcdn\\.com", "Cookie consent"),
    ("ketchjs\\.com", "Cookie consent"),
    ("jsdelivr\\.net", "Script CDN"),
    ("onetrust\\.com", "Cookie consent"),
    ("datadoghq\\.com", "Telemetry"),
]

# Always spliced, never checked or logged -- large binary CDN traffic where
# there's nothing meaningful to authorize per-user (the show-level decision
# already happened at the manifest/playback-token request, which IS bumped).
TRUSTED_DOMAINS = [
    ("gccrunchyroll\\.com", "Crunchyroll raw video CDN"),
    ("crunchyrollcdn\\.com", "Crunchyroll raw video CDN"),
]

# What Crunchyroll's player needs, which a category or schedule listing one of
# these names never blocks for the people Crunchyroll is switched on for. Not
# Vimeo: it is a video site of its own, so a parent's block of it stands (internal #823).
_VIDEO_SITES = (r"vimeo\.com",)
PLAYER_NEEDS = frozenset(
    pattern for pattern, _note in GLOBAL_SPLICE_DOMAINS + TRUSTED_DOMAINS if pattern not in _VIDEO_SITES
)

# Crunchyroll's own paths -- defense-in-depth for request shapes the
# classifier doesn't specifically recognize.
#
# No blanket `^/playback/v[0-9]+/` or `^/content/v[0-9]+/` rule here:
# `/playback/v.../` is fully covered by PLAYBACK_URL_RE (the hard gate --
# no manifest, no video, without passing user_has_show()); a blanket
# `/content/v.../` rule would let an unrecognized request under that
# prefix fall through to proxy/authz_helper.py's OTHER-kind fallback
# (which consults exactly this list) and be allowed regardless of show
# ownership. The narrower replacements below make an unrecognized shape
# under either prefix fail CLOSED (denied, `path_not_allowed`) instead
# of open.
#
# The `discover/` rule below excludes `up_next` by name even though
# `/content/v.../discover/up_next/` lives under the same prefix:
# UP_NEXT_URL_RE fully gates that shape in common/cr_urls.py's
# classify() before path rules are ever consulted, and it's also in
# cr_urls.GUARDED_MARKERS so an unrecognized variant fails closed too --
# the negative lookahead here is a third, belt-and-suspenders layer.
STATIC_FILE_PATH = r"^(?!/content/|/playback/)[^?#]*\.(css|js|png|jpg|jpeg|gif|svg|webp|json|woff2?)$"

CRUNCHYROLL_PATHS = [
    r"^/$", r"^/\?",
    r"^/login", r"^/auth", r"^/api",
    r"^/simulcastcalendar", r"^/news",
    r"^/assets", r"^/browser", r"^/build/", r"^/config", r"^/cdn",
    r"^/assets/", r"^/css/", r"^/js/", r"^/images/",
    # A static file: the extension ends the path itself, not a query
    # (`/x?y=.js`), and never under the content or playback APIs (internal #463).
    STATIC_FILE_PATH,
    r"^/discover",
    r"^/config-delta/",
    r"^/subs/v[0-9]+/",
    r"^/callback",
    r"^/accounts/v[0-9]+/",
    r"^/f/v[0-9]+/",
    # Id-free content API: catalogue browse, watch history, and the
    # personalized/home feed rows all live under this prefix -- but NOT
    # up_next (excluded by name; see the long comment above for why this
    # is safe even though up_next also starts with `discover/`).
    r"^/content/v[0-9]+/discover/(?!up_next/)",
    # accountUuid/watchlist -- carries no series/episode id to check.
    r"^/content/v[0-9]+/[^/]+/watchlist",
    r"^/i18n/", r"^/skip-events/",
    r"^/content/v[0-9]+/.*playheads",
    r"^/v1/track", r"^/v1/p$",
    r"/content-reviews/",
    r"^/v1/",
    # The video player's DRM licence (`/license/v1/license/widevine`) and
    # its "next episode" suggestion (`/recommendations/v1/next/web/<id>`).
    # Both were allowed only by the old `/v1/`-anywhere rule, so narrowing
    # it to `^/v1/` stopped every episode playing (2026-12-11). A licence
    # carries no show id and plays nothing without the manifest, which only
    # the show-gated play call leads to; a suggestion is metadata, like
    # up_next.
    r"^/license/v[0-9]+/",
    r"^/recommendations/v[0-9]+/",
    # The player's manifest since 2026-12-14, when it moved from
    # `/playback/v2/manifest/<id>`. Its token names no show; the player gets
    # it from `/playback/v3/<id>/.../play`, which PLAYBACK_URL_RE gates.
    r"^/playlist/v[0-9]+/manifest/",
    # "Top 10"-style recommendation rows on the discover/home page (internal #4).
    r"^/personalization/v[0-9]+/",
]

# Rules earlier releases gave that matched far more than their comments
# said: `/v1/` anywhere in a path, and any path or query ending in a file
# extension (internal #463). Each is removed once from an install that was given
# it (common/integration_switch.py), and its narrower replacement above
# arrives as a new rule.
RETIRED_PATHS = (
    r"\.(css|js|png|jpg|jpeg|gif|svg|webp|json|woff2?)$",
    r"/v1/",
)
