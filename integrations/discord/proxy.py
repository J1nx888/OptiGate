"""The proxy's check for Discord's website (proxy/authz_helper.py's
_HOST_DECISIONS; design "The join decision", captures D1-D5).

The site is decrypted only for the devices of the people Discord is
switched on for (sni_helper, design Q1), so a person it isn't on for
never reaches this check; one switched off a moment ago is allowed,
unlogged.

For a switched-on person, every request that makes them a member of a
server or shows them one is decided by decision.JoinPolicy and logged:

  - POST /api/v<n>/invites/<code>                (join by invite)
  - PUT  /api/v<n>/guilds/<id>/members/@me       (Discover join; with
                                                  lurker=true a preview)
  - PUT  /api/v<n>/guilds/<id>/requests/@me      (join questions)
  - POST /api/v<n>/oauth2/authorize?...guilds.join (an app allowed to add
                                                  the person to servers)
  - any other POST or PUT under /invites/, a join of a server whose id
    isn't one, or a path spelled so that it could hide a join (paths.py)
                                                 (an unknown join route)

A request is judged by its address as Squid wrote it, which is what
Discord is sent (squid_helper.Field); a write without one is refused.

The invite page's own GET /api/v<n>/invites/<code> passes, and starts the
invite lookup in the background (lookup.BackgroundResolver), so the join
that usually follows finds the answer already kept. Leaving a server
(DELETE /api/v<n>/users/@me/guilds/<id>) and every other request pass,
unlogged. The API version is optional, as Discord accepts it. A logged
path never carries a whole invite code: only its first characters.
Rows carry the server's id and name in series_id/series_name.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import parse_qs, unquote_plus

import integration_registry
from access_log_writer import Decision
from proxy_request import RequestLog
from squid_helper import Field

from og_integrations.discord.decision import JoinPolicy, JoinVerdict
from og_integrations.discord.lookup import BackgroundResolver, InviteCode
from og_integrations.discord.paths import WritePath

KEY = "discord"

_API = r"/api(?:/v[0-9]+)?"
_INVITE = re.compile(_API + r"/invites/(?P<code>[^/]+)/?")
_UNDER_INVITES = re.compile(_API + r"/invites(?:/.*)?")
_GUILD_JOIN = re.compile(_API + r"/guilds/(?P<server>[^/]+)/(?P<what>members|requests)/(?:@|%40)me/?")
_SERVER_ID = re.compile(r"[0-9]{1,20}")
_APP_AUTHORIZE = re.compile(_API + r"/oauth2/authorize/?")
# The permission to add the person to servers.
_JOIN_PERMISSION = "guilds.join"
_WRITES = ("POST", "PUT")

# One per helper process: the lookups it has running.
RESOLVER = BackgroundResolver()


class JoinKind(Enum):
    INVITE = "invite"
    GUILD = "guild"
    APP = "app"
    UNKNOWN_ROUTE = "unknown_route"
    INVITE_PAGE = "invite_page"
    NONE = "none"


@dataclass(frozen=True)
class JoinRequest:
    """A request's join shape, from its method and path. `preview`: a
    Discover preview (lurker=true), which reads a server without joining."""

    kind: JoinKind
    path: str
    code: InviteCode | None = None
    server_id: str | None = None
    preview: bool = False

    _NO_ADDRESS = "/"

    @classmethod
    def classify(cls, method: str, path: str) -> JoinRequest:
        method = (method or "").upper()

        if not isinstance(path, Field):
            kind = JoinKind.UNKNOWN_ROUTE if method in _WRITES else JoinKind.NONE
            return cls(kind, cls._NO_ADDRESS)

        raw_path, _, query = path.raw.partition("?")
        invite = _INVITE.fullmatch(raw_path)
        code = None if invite is None else InviteCode.parse(invite["code"])

        if method == "GET":
            if code is not None:
                return cls(JoinKind.INVITE_PAGE, path, code=code)
            return cls(JoinKind.NONE, path)

        if method not in _WRITES:
            return cls(JoinKind.NONE, path)

        write = WritePath(raw_path)
        if not write.is_plain():
            return cls(JoinKind.UNKNOWN_ROUTE, write.loggable())

        if invite is not None and method == "POST":
            return cls(JoinKind.INVITE, path, code=code)

        guild = _GUILD_JOIN.fullmatch(raw_path)
        if guild is not None and method == "PUT":
            if _SERVER_ID.fullmatch(guild["server"]) is None:
                return cls(JoinKind.UNKNOWN_ROUTE, raw_path)

            lurker = parse_qs(query).get("lurker", [])
            preview = guild["what"] == "members" and "true" in (value.lower() for value in lurker)
            return cls(JoinKind.GUILD, path, server_id=guild["server"], preview=preview)

        if _APP_AUTHORIZE.fullmatch(raw_path) and _JOIN_PERMISSION in unquote_plus(query).lower():
            return cls(JoinKind.APP, raw_path)

        if _UNDER_INVITES.fullmatch(raw_path):
            return cls(JoinKind.UNKNOWN_ROUTE, path)
        return cls(JoinKind.NONE, path)

    def logged_path(self) -> str:
        """The path for a log row: an invite code cut to its first
        characters, and a path whose code isn't one cut after /invites/."""
        if self.code is not None:
            return self.path.replace(self.code.value, self.code.masked(), 1)

        found = _INVITE.match(self.path.partition("?")[0])
        if found is not None:
            return self.path[:found.start("code")] + "…"
        return self.path


def _verdict(conn, user_id: int, request: JoinRequest) -> JoinVerdict:
    policy = JoinPolicy(conn)
    if request.kind is JoinKind.INVITE:
        return policy.by_invite(user_id, request.code)
    if request.kind is JoinKind.GUILD:
        return policy.by_server(user_id, request.server_id, request.preview)
    if request.kind is JoinKind.APP:
        return policy.app_can_join()
    return policy.unknown_route()


def decide(conn, device, user, hostname, path, referer, client_ip, local_ip, method="-") -> Decision:
    """authz_helper's check for Discord's site. `referer` and `local_ip`
    are part of every host check's arguments; Discord needs neither."""
    request = JoinRequest.classify(method, path)
    if request.kind is JoinKind.NONE:
        return Decision.allow()

    log = RequestLog.of(device, user, hostname, request.logged_path(), client_ip)
    if not integration_registry.enabled_for_user(conn, KEY, log.user_id):
        return Decision.allow()

    if request.kind is JoinKind.INVITE_PAGE:
        RESOLVER.start(request.code)
        return Decision.allow()

    verdict = _verdict(conn, log.user_id, request)
    return Decision(verdict.allowed, (log.entry(verdict.allowed, verdict.reason, verdict.server_id,
                                                verdict.server_name),))
