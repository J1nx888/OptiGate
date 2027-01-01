"""Old classic-interface page URL -> its page in the admin app (the internal planning notes).

The classic interface is gone (20c), but its addresses live on in
bookmarks, browser history and an installed app's old start address, so
dashboard.py answers each one with a redirect built here. Only the query
keys a page actually understands are carried over; the old flash keys
(message, error) never are. Built from a fixed route table and a fixed
query-key allowlist, so it can never produce an open redirect."""
from __future__ import annotations

import re
from urllib.parse import urlencode

SPA_BASE = "/app"

# The classic pages' Flask rules: dashboard.py routes each one (GET only)
# to its redirect. Every rule must match a pattern in _ROUTES below;
# tests/test_classic_redirects.py checks both lists together.
CLASSIC_PAGE_RULES: tuple[str, ...] = (
    "/",
    "/report",
    "/users",
    "/users/<int:item_id>",
    "/domains",
    "/domains/<int:item_id>",
    "/adguard-allowlist/<int:item_id>",
    "/allowlist-groups/<int:item_id>",
    "/categories",
    "/categories/<int:item_id>",
    "/schedules",
    "/schedules/<int:item_id>",
    "/devices",
    "/devices/<int:item_id>",
    "/groups/<int:item_id>",
    "/integrations",
    "/integrations/crunchyroll",
    "/integrations/youtube",
    "/health",
    "/events",
    "/settings",
)

_ROUTES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^/$"), "/home"),
    (re.compile(r"^/report$"), "/report"),
    (re.compile(r"^/users$"), "/users"),
    (re.compile(r"^/users/(\d+)$"), r"/users/\1"),
    (re.compile(r"^/domains$"), "/domains"),
    (re.compile(r"^/domains/(\d+)$"), r"/domains/\1"),
    (re.compile(r"^/adguard-allowlist/(\d+)$"), r"/allowlist/\1"),
    (re.compile(r"^/allowlist-groups/(\d+)$"), r"/allowlist-groups/\1"),
    (re.compile(r"^/categories$"), "/categories"),
    (re.compile(r"^/categories/(\d+)$"), r"/categories/\1"),
    (re.compile(r"^/schedules$"), "/schedules"),
    (re.compile(r"^/schedules/(\d+)$"), r"/schedules/\1"),
    (re.compile(r"^/devices$"), "/devices"),
    (re.compile(r"^/devices/(\d+)$"), r"/devices/\1"),
    (re.compile(r"^/groups/(\d+)$"), r"/groups/\1"),
    (re.compile(r"^/integrations$"), "/integrations"),
    (re.compile(r"^/integrations/crunchyroll$"), "/integrations/crunchyroll"),
    (re.compile(r"^/integrations/youtube$"), "/integrations/youtube"),
    (re.compile(r"^/health$"), "/health"),
    (re.compile(r"^/events$"), "/events"),
    (re.compile(r"^/settings$"), "/settings"),
]

KEPT_QUERY_KEYS = (
    "page", "per_page", "q", "target", "user_id", "group_id", "device_id", "user",
    "status", "days", "show_routine", "show_native_blocks", "domain", "from", "prefill_path",
)


def spa_url_for(path: str, args) -> str | None:
    """The admin app's URL for an old classic page, or None if it had no
    page there (e.g. /blocked, a form's POST address)."""
    for pattern, target in _ROUTES:
        match = pattern.match(path)
        if not match:
            continue
        spa_path = match.expand(target)
        query = [(key, value) for key in KEPT_QUERY_KEYS for value in args.getlist(key)]
        suffix = f"?{urlencode(query)}" if query else ""
        return f"{SPA_BASE}{spa_path}{suffix}"
    return None
