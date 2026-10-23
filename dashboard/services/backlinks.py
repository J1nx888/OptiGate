"""'Back to where you came from' (internal #133), shared by the classic back_link
helper and the API's GET /lookups/origin (the internal planning notes).

A link from one detail page into another carries `from=<kind>:<id>` (e.g. a
user's device list links to /devices/7?from=user:3), and the destination's
back link then reads "Back to <that user>" alongside its usual "All
devices". Only a known kind plus a numeric id is accepted, and the target
URL is always built by the caller (url_for in the classic pages, a fixed
kind -> path table in the SPA) -- never taken from the request -- so the
parameter can't be turned into an open redirect. (Moved from dashboard.py;
the old private names there are aliases.)"""
from __future__ import annotations

import re

import matching

# kind -> (classic endpoint, id argument, what to call it, query for its name)
BACK_KINDS = {
    "user": ("user_detail", "user_id", "user", "SELECT display_name FROM users WHERE id = ?"),
    "group": ("group_detail", "group_id", "group", "SELECT name FROM groups WHERE id = ?"),
    "device": (
        "device_detail", "device_id", "device",
        "SELECT COALESCE(NULLIF(label, ''), mac_address) FROM devices WHERE id = ?",
    ),
    "schedule": ("schedule_detail", "schedule_id", "schedule", "SELECT name FROM schedules WHERE id = ?"),
    "category": ("category_detail", "category_id", "category", "SELECT name FROM categories WHERE id = ?"),
    "domain": ("domain_detail", "domain_id", "domain", "SELECT pattern FROM domains WHERE id = ?"),
    "allowlist_group": (
        "allowlist_group_detail", "group_id", "Global Allow group",
        "SELECT name FROM allowlist_groups WHERE id = ?",
    ),
    "allowlist": (
        "adguard_allowlist_detail", "allowlist_id", "Global Allow entry",
        "SELECT pattern FROM adguard_allowlist WHERE id = ?",
    ),
}
BACK_FROM_RE = re.compile(r"^(" + "|".join(BACK_KINDS) + r"):([1-9][0-9]{0,9})$")


def valid_back_from(value: str | None) -> str | None:
    """`value` if it is a well-formed from token, else None."""
    return value if value and BACK_FROM_RE.match(value) else None


def resolve_origin(conn, token: str | None) -> dict | None:
    """{"kind", "id", "name"} for a well-formed, existing `from` token, else
    None. Same validation as the classic back link: only a known kind plus a
    numeric id is accepted, so it can't become an open redirect (the SPA
    builds the URL from `kind` itself). Domain patterns are shown the way
    the admin typed them (dashboard._pattern_display_filter)."""
    token = valid_back_from(token)
    if not token:
        return None
    kind, raw_id = token.split(":")
    _endpoint, _id_arg, _noun, sql = BACK_KINDS[kind]
    row = conn.execute(sql, (int(raw_id),)).fetchone()
    if row is None:
        return None
    name = row[0]
    if kind in ("domain", "allowlist"):
        name = matching.pattern_to_wildcard(name or "") or (name or "")
    return {"kind": kind, "id": int(raw_id), "name": name}
