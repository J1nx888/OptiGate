"""The Watch page's origin and the embed check's Referer gate (internal #174,
internal #266), shared by every curated integration: the proxy allows an
embedded player only when the request's Referer names this origin, and
the dashboard uses it for the Watch page's address.

The Watch page is served at the kids' origin only
(household_origins.HouseholdOrigins.kids, port 443)."""
from __future__ import annotations

import re
import sqlite3
from urllib.parse import urlsplit

from household_origins import HouseholdOrigins


def _origin(host: str, port: int | None) -> str:
    host = host.lower().rstrip(".")
    return f"https://{host}" if port in (None, 443) else f"https://{host}:{port}"


def canonical_watch_origin(conn: sqlite3.Connection) -> str:
    """Where kids open the Watch page: https://optigate.home, the kids'
    origin on port 443 (internal #174)."""
    return HouseholdOrigins.for_household(conn).kids


def watch_origins(conn: sqlite3.Connection) -> frozenset[str]:
    """Every origin a genuine Watch page can be served from: the kids'
    origin only. kids-tls refuses a connection that names anything else."""
    return frozenset({canonical_watch_origin(conn)})


def referer_origin(referer: str | None) -> str | None:
    """The https origin a Referer header names, or None (absent, "-",
    malformed, or not https)."""
    if not referer or referer == "-":
        return None
    try:
        parts = urlsplit(referer)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname:
        return None
    return _origin(parts.hostname, port)


_SAFE_HOST = re.compile(r"^[a-z0-9.\-\[\]:]{1,253}$")
_SAFE_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]{0,15}$")


def describe_referer(referer: str | None) -> str:
    """What a refused embed's Referer named, for the proxy's log (internal #266):
    "absent", "malformed", or scheme://host[:port]. Never the path or
    query, and nothing that could break a log line."""
    if not referer or referer == "-":
        return "absent"
    try:
        parts = urlsplit(referer)
        port = parts.port
    except ValueError:
        return "malformed"

    scheme, host = parts.scheme.lower(), (parts.hostname or "")
    if not _SAFE_SCHEME.match(scheme) or not _SAFE_HOST.match(host):
        return "malformed"
    return f"{scheme}://{host}" if port is None else f"{scheme}://{host}:{port}"
