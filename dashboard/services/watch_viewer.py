"""Who is watching on the Watch page, and whether an integration's
section of it may play for them (docs/dashboard/watch-backend.md).
Shared by every integration watched there: each one registers a
WatchSection saying how a person is switched on and what blocks it right
now, and gets the same checks in the same order. Kid-facing: the caller
is identified by source IP only, never by anything the request says."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

import device_identity
import watch_origin
from policy_class import bump_eligible
from services.result import ServiceError

_DEVICE_SQL = (
    "SELECT d.*, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login, "
    "COALESCE(g.ignored, 0) AS group_ignored "
    "FROM devices d LEFT JOIN groups g ON g.id = d.group_id WHERE d.id = ?"
)


@dataclass(frozen=True)
class Viewer:
    """The device asking, its person if known, and whether the proxy can
    check its encrypted traffic (an embedded player needs that)."""
    device: sqlite3.Row
    user: sqlite3.Row | None
    bump_ok: bool

    @property
    def name(self) -> str:
        if self.user is not None:
            return self.user["display_name"]
        return self.device["label"] or "this device"

    @property
    def requester(self) -> tuple[int | None, int | None]:
        """(user_id, device_id) a request or search is recorded under: the
        person when known, else the device."""
        if self.user is not None:
            return self.user["id"], None
        return None, self.device["id"]


@dataclass(frozen=True)
class WatchSection:
    """One integration's part of the Watch page. `not_on` and `blocked`
    are the (code, text) of its refusals; `not_on`'s text may name the
    viewer as {name}."""
    key: str
    switched_on: Callable[[sqlite3.Connection, sqlite3.Row], bool]
    # `(kind, name)` of what blocks the service for the device right now
    # (a category, schedule or domain rule), else None.
    block_reason: Callable[[sqlite3.Connection, sqlite3.Row], tuple[str, str] | None]
    not_on: tuple[str, str]
    blocked: tuple[str, str]
    # The table of the section's requests (user_id, device_id, status),
    # for the Kids Dashboard's "requests waiting" line; None if it
    # counts its own (YouTube's `youtube_waiting`).
    request_table: str | None = None


@dataclass(frozen=True)
class Access:
    """What one section's checks found for one viewer."""
    key: str
    switched_on: bool
    blocked_by: tuple[str, str] | None = None

    @property
    def blocked_now(self) -> bool:
        return self.blocked_by is not None


_SECTIONS: dict[str, WatchSection] = {}


def register(section: WatchSection) -> None:
    _SECTIONS[section.key] = section


def section(key: str) -> WatchSection:
    """An unknown key raises KeyError."""
    return _SECTIONS[key]


def sections() -> tuple[WatchSection, ...]:
    return tuple(_SECTIONS.values())


def resolve_viewer(conn, client_ip: str | None) -> Viewer | None:
    if not client_ip:
        return None
    device = device_identity.resolve_device(conn, client_ip)
    if device is None:
        return None
    full = conn.execute(_DEVICE_SQL, (device["id"],)).fetchone()
    return Viewer(
        device=full,
        user=device_identity.resolve_user_for_device(conn, device),
        bump_ok=bump_eligible(full, bool(full["group_ignored"])),
    )


def access(conn, viewer: Viewer, key: str) -> Access:
    checks = section(key)
    return Access(key, checks.switched_on(conn, viewer.device), checks.block_reason(conn, viewer.device))


def require_curated(viewer: Viewer | None, found: Access | None) -> Viewer:
    """The viewer, or the first refusal: unknown device, not switched on
    for this section, no certificate, blocked right now. `found` is
    access() for the section (None only with no viewer)."""
    if viewer is None or found is None:
        raise ServiceError("watch.unknown_device", "OptiGate doesn't know this device yet.", status=403)
    checks = section(found.key)
    if not found.switched_on:
        code, text = checks.not_on
        raise ServiceError(code, text, params={"name": viewer.name}, status=403)
    if not viewer.bump_ok:
        raise ServiceError("watch.needs_bump",
                           "This device needs OptiGate's filtering certificate before videos can play here.",
                           status=403)
    if found.blocked_now:
        code, text = checks.blocked
        raise ServiceError(code, text, status=403)
    return viewer


def _reason(viewer: Viewer | None, found: Access | None) -> str | None:
    """require_curated()'s refusal as a reason code, None when it would pass."""
    if viewer is None or found is None:
        return "unknown"
    if not found.switched_on:
        return "not_curated"
    if not viewer.bump_ok:
        return "needs_bump"
    if found.blocked_now:
        return "blocked_now"
    return None


def availability(conn, viewer: Viewer | None, known: dict[str, Access] | None = None) -> dict[str, dict]:
    """Per section: whether it would play for this viewer and, if not,
    why, in require_curated()'s order. `known` passes checks the caller
    already ran."""
    out = {}
    for checks in sections():
        found = None
        if viewer is not None:
            found = (known or {}).get(checks.key) or access(conn, viewer, checks.key)
        blocked_by = found.blocked_by if found is not None else None
        reason = _reason(viewer, found)
        out[checks.key] = {
            "available": reason is None,
            "reason": reason,
            "blocked_by": {"kind": blocked_by[0], "name": blocked_by[1]} if blocked_by else None,
        }
    return out


def origin_ok(conn, host: str) -> bool:
    """Whether the page was opened at an address the embed check accepts
    (see watch_origin.watch_origins)."""
    hosts = {urlsplit(origin).netloc for origin in watch_origin.watch_origins(conn)}
    return host.lower() in hosts
