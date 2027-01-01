"""Whether a switched-on person may join or preview a server (internal #140,
design "The join decision"). proxy.py classifies the request and writes
the log row; this module decides.

  - Join by invite: the invite's server, from the lookup (its cache,
    else Discord). Approved for this person: allowed. Not approved, an
    invite Discord doesn't know, or a lookup that failed: refused
    (design Q3, fail closed).
  - Discover join or preview, join questions: the server id in the path,
    approved for this person or refused (design O6).
  - Any other write under /invites/, or a join of a server whose id
    isn't one: refused, so a change on Discord's side shows up in the
    Report instead of passing silently.
  - An app allowed to add the person to servers: refused, since it does
    so from outside, where nothing is checked (internal #823).

Approvals are per person (design Q2): dc_approvals.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable

from og_integrations.discord.lookup import InviteCode, InviteLookup, Outcome, ServerStore

SERVER_APPROVED = "dc_server_approved"
SERVER_NOT_APPROVED = "dc_server_not_approved"
PREVIEW_NOT_APPROVED = "dc_preview_not_approved"
INVITE_UNKNOWN = "dc_invite_unknown"
LOOKUP_FAILED = "dc_lookup_failed"
UNKNOWN_JOIN_ROUTE = "dc_unknown_join_route"
APP_CAN_JOIN = "dc_app_can_join"


@dataclass(frozen=True)
class JoinVerdict:
    """A decided join: whether it passes, why, and the server when known."""

    allowed: bool
    reason: str
    server_id: str | None = None
    server_name: str | None = None


class Approvals:
    """dc_approvals: the servers each person may join."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def approved(self, user_id: int | None, server_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM dc_approvals WHERE user_id = ? AND server_id = ?", (user_id, server_id),
        ).fetchone()
        return row is not None

    def count(self, user_id: int) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM dc_approvals WHERE user_id = ?", (user_id,)).fetchone()[0]


class JoinPolicy:
    """Decides one person's join or preview."""

    def __init__(self, conn: sqlite3.Connection,
                 lookup: Callable[[sqlite3.Connection], InviteLookup] = InviteLookup) -> None:
        self._conn = conn
        self._lookup = lookup
        self._approvals = Approvals(conn)
        self._servers = ServerStore(conn)

    def by_invite(self, user_id: int | None, code: InviteCode | None) -> JoinVerdict:
        if code is None:
            return JoinVerdict(False, INVITE_UNKNOWN)

        found = self._lookup(self._conn).resolve(code)
        if found.outcome is Outcome.FAILED:
            return JoinVerdict(False, LOOKUP_FAILED)
        if found.outcome is Outcome.UNKNOWN:
            return JoinVerdict(False, INVITE_UNKNOWN)
        return self._server(user_id, found.server_id, SERVER_NOT_APPROVED)

    def by_server(self, user_id: int | None, server_id: str, preview: bool) -> JoinVerdict:
        refused = PREVIEW_NOT_APPROVED if preview else SERVER_NOT_APPROVED
        return self._server(user_id, server_id, refused)

    @staticmethod
    def unknown_route() -> JoinVerdict:
        return JoinVerdict(False, UNKNOWN_JOIN_ROUTE)

    @staticmethod
    def app_can_join() -> JoinVerdict:
        return JoinVerdict(False, APP_CAN_JOIN)

    def _server(self, user_id: int | None, server_id: str, refused: str) -> JoinVerdict:
        name = self._name(server_id)
        if self._approvals.approved(user_id, server_id):
            return JoinVerdict(True, SERVER_APPROVED, server_id, name)
        return JoinVerdict(False, refused, server_id, name)

    def _name(self, server_id: str) -> str | None:
        row = self._servers.get(server_id)
        return None if row is None else row["name"]
