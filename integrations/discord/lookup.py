"""Which server an invite is for, and a server's name from its id
(internal #140, design "Naming the server"; captures D8 and V3).

  - InviteLookup asks Discord's no-login invite lookup
    (GET /invites/<code>) and keeps the answer in dc_invites: until the
    invite expires, at most config.INVITE_KEEP; a code Discord doesn't
    know, config.UNKNOWN_KEEP. A failure is never kept, so the next join
    asks again. The box caps its own lookups (LookupCap), since Discord
    sends no rate-limit headers for them.
  - GuildPreview names a server known only by its id (a Discover join)
    with the integration's bot token. No token, or no preview: None, and
    the parent sees the id.
  - BackgroundResolver runs a lookup on a thread of its own, so the
    proxy check that starts it never waits.

Every server named is kept in dc_servers. The inviter in a lookup's
answer is never read. An invite code appears in a log line only cut to
its first characters (InviteCode.masked()). Stdlib only: the proxy image
runs this module.
"""
from __future__ import annotations

import http.client
import json
import re
import sqlite3
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import db
import stored_secrets
from http_errors import error_body

from og_integrations.discord import config

USER_AGENT = "OptiGate"
MAX_RESPONSE_BYTES = 256 * 1024
# Discord's invite types (capture D8): only a server invite names a server.
SERVER_INVITE = 0
# Discord's nsfw_level values marking a server age-restricted (design Q6).
AGE_RESTRICTED_LEVELS = (1, 3)
_STAMP = "%Y-%m-%dT%H:%M:%SZ"


class LookupFailed(RuntimeError):
    """Discord couldn't be asked, or answered something unexpected. The
    caller fails closed."""


class UtcTime:
    """The stored time format: fixed-width UTC, comparable as text, like
    db.now_iso()."""

    @staticmethod
    def now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def stamp(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime(_STAMP)

    @staticmethod
    def parse(text: Any) -> datetime | None:
        """Discord's or our own time, or None when there is none."""
        if not isinstance(text, str) or not text:
            return None

        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class InviteCode:
    """An invite code as it appears in a path. Only letters, digits and
    dashes are a code; anything else is never sent to Discord."""

    value: str

    _SHAPE = re.compile(r"[A-Za-z0-9-]{2,64}")
    _SHOWN = 2

    def __post_init__(self) -> None:
        if not self._SHAPE.fullmatch(self.value or ""):
            raise ValueError("not an invite code")

    @classmethod
    def parse(cls, value: str) -> InviteCode | None:
        try:
            return cls(value)
        except ValueError:
            return None

    def masked(self) -> str:
        return self.value[:self._SHOWN] + "…"


@dataclass(frozen=True)
class Server:
    """A server as Discord names it. `age_restricted` None: this answer
    didn't say (a guild preview carries no nsfw_level)."""

    server_id: str
    name: str
    icon: str | None
    age_restricted: bool | None

    _ID = re.compile(r"[0-9]{1,20}")

    def __post_init__(self) -> None:
        if not self.is_id(self.server_id) or not self.name:
            raise ValueError("not a server")

    @classmethod
    def is_id(cls, value: Any) -> bool:
        return isinstance(value, str) and cls._ID.fullmatch(value) is not None

    @classmethod
    def from_answer(cls, guild: Any) -> Server:
        if not isinstance(guild, dict):
            raise LookupFailed("no server in Discord's answer")

        level = guild.get("nsfw_level")
        icon = guild.get("icon")
        try:
            return cls(
                server_id=str(guild.get("id") or ""),
                name=str(guild.get("name") or ""),
                icon=icon if isinstance(icon, str) else None,
                age_restricted=None if not isinstance(level, int) else level in AGE_RESTRICTED_LEVELS,
            )
        except ValueError:
            raise LookupFailed("an unexpected server in Discord's answer") from None


class ServerStore:
    """dc_servers: every server OptiGate has named."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def keep(self, server: Server, now: datetime) -> None:
        """Adds or refreshes the server. An answer that doesn't say whether
        it is age-restricted keeps what an earlier one said."""
        stamp = UtcTime.stamp(now)
        self._conn.execute(
            "INSERT INTO dc_servers (server_id, name, icon, age_restricted, first_seen_at, refreshed_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (server_id) DO UPDATE SET name = excluded.name, icon = excluded.icon, "
            "age_restricted = CASE WHEN ? IS NULL THEN dc_servers.age_restricted ELSE excluded.age_restricted END, "
            "refreshed_at = excluded.refreshed_at",
            (server.server_id, server.name, server.icon, int(bool(server.age_restricted)), stamp, stamp,
             server.age_restricted),
        )

    def get(self, server_id: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM dc_servers WHERE server_id = ?", (server_id,)).fetchone()


@dataclass(frozen=True)
class _Answer:
    status: int
    body: bytes


class _NoRedirect(HTTPRedirectHandler):
    """A redirect is an error: it must never carry the bot token elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (urllib's signature)
        return None


class DiscordApi:
    """Requests to Discord's API. Environment proxy variables are
    ignored: the proxy helper must never call back through the Squid
    waiting for its verdict."""

    def __init__(self, timeout: float = config.LOOKUP_TIMEOUT_SECONDS) -> None:
        self._timeout = timeout
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def get(self, path: str, headers: Mapping[str, str] | None = None) -> _Answer:
        """The answer, an HTTP error status included. Only a failure to
        reach Discord raises, with nothing of the request in the message."""
        return self._send(Request(config.API_BASE + path, headers=self._headers(headers)))

    def post_form(self, path: str, form: Mapping[str, str], headers: Mapping[str, str] | None = None) -> _Answer:
        """A form POST (Discord's OAuth2 endpoints), answered like get()."""
        body = urlencode(form).encode("ascii")
        return self._send(Request(config.API_BASE + path, data=body, method="POST", headers={
            **self._headers(headers), "Content-Type": "application/x-www-form-urlencoded"}))

    @staticmethod
    def _headers(headers: Mapping[str, str] | None) -> dict[str, str]:
        return {"Accept": "application/json", "User-Agent": USER_AGENT, **(headers or {})}

    def _send(self, request: Request) -> _Answer:
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                return _Answer(response.status, response.read(MAX_RESPONSE_BYTES))
        except HTTPError as exc:
            return _Answer(exc.code, error_body(exc, MAX_RESPONSE_BYTES))
        except (URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            raise LookupFailed(f"could not reach Discord ({type(exc).__name__})") from None

    @staticmethod
    def decode(body: bytes) -> dict[str, Any]:
        try:
            decoded = json.loads(body)
        except ValueError:
            raise LookupFailed("Discord sent malformed JSON") from None
        if not isinstance(decoded, dict):
            raise LookupFailed("Discord sent an unexpected answer")
        return decoded


class LookupCap:
    """At most config.LOOKUP_CAP invite lookups in any
    config.LOOKUP_CAP_WINDOW, counted in dc_lookups across every process."""

    def __init__(self, conn: sqlite3.Connection, limit: int = config.LOOKUP_CAP,
                 window=config.LOOKUP_CAP_WINDOW) -> None:
        self._conn = conn
        self._limit = limit
        self._window = window

    def take(self, now: datetime) -> bool:
        """Whether one more lookup may be made now; if so, it is counted."""
        since = UtcTime.stamp(now - self._window)
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM dc_lookups WHERE looked_up_at < ?", (since,))
            used = self._conn.execute("SELECT COUNT(*) FROM dc_lookups").fetchone()[0]
            if used >= self._limit:
                return False

            self._conn.execute("INSERT INTO dc_lookups (looked_up_at) VALUES (?)", (UtcTime.stamp(now),))
        return True


class Outcome(Enum):
    SERVER = "server"
    UNKNOWN = "unknown"
    FAILED = "failed"


@dataclass(frozen=True)
class Resolution:
    """What an invite is for: a server, an invite Discord doesn't know (or
    one that isn't for a server), or "couldn't check"."""

    outcome: Outcome
    server_id: str | None = None
    detail: str | None = None


class InviteCache:
    """dc_invites: each code's answer until its keep_until."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def find(self, code: InviteCode, now: datetime) -> Resolution | None:
        row = self._conn.execute(
            "SELECT server_id FROM dc_invites WHERE code = ? AND keep_until > ?", (code.value, UtcTime.stamp(now)),
        ).fetchone()
        if row is None:
            return None

        if row["server_id"] is None:
            return Resolution(Outcome.UNKNOWN)
        return Resolution(Outcome.SERVER, row["server_id"])

    def remember(self, code: InviteCode, server_id: str | None, expires_at: datetime | None, now: datetime) -> None:
        keep = config.INVITE_KEEP if server_id is not None else config.UNKNOWN_KEEP
        keep_until = now + keep
        if expires_at is not None and expires_at < keep_until:
            keep_until = expires_at
        self._conn.execute(
            "INSERT INTO dc_invites (code, server_id, expires_at, checked_at, keep_until) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (code) DO UPDATE SET server_id = excluded.server_id, expires_at = excluded.expires_at, "
            "checked_at = excluded.checked_at, keep_until = excluded.keep_until",
            (code.value, server_id, None if expires_at is None else UtcTime.stamp(expires_at),
             UtcTime.stamp(now), UtcTime.stamp(keep_until)),
        )

    def forget_expired(self, now: datetime) -> None:
        self._conn.execute("DELETE FROM dc_invites WHERE keep_until <= ?", (UtcTime.stamp(now),))


class InviteLookup:
    """Resolves an invite code to its server: the cache, else Discord."""

    _NOT_FOUND = 404

    def __init__(self, conn: sqlite3.Connection, api: DiscordApi | None = None,
                 now: Callable[[], datetime] = UtcTime.now) -> None:
        self._conn = conn
        self._api = api or DiscordApi()
        self._now = now
        self._cache = InviteCache(conn)
        self._servers = ServerStore(conn)
        self._cap = LookupCap(conn)

    def resolve(self, code: InviteCode) -> Resolution:
        now = self._now()
        cached = self._cache.find(code, now)
        if cached is not None:
            return cached

        if not self._cap.take(now):
            return Resolution(Outcome.FAILED, detail="the box's lookup cap is reached")

        try:
            answer = self._api.get(f"/invites/{quote(code.value, safe='')}?with_expiration=true")
            return self._record(code, answer, now)
        except LookupFailed as exc:
            return Resolution(Outcome.FAILED, detail=str(exc))

    def _record(self, code: InviteCode, answer: _Answer, now: datetime) -> Resolution:
        if answer.status == self._NOT_FOUND:
            self._cache.remember(code, None, None, now)
            return Resolution(Outcome.UNKNOWN)
        if answer.status != http.HTTPStatus.OK:
            return Resolution(Outcome.FAILED, detail=f"Discord answered HTTP {answer.status}")

        data = DiscordApi.decode(answer.body)
        expires_at = UtcTime.parse(data.get("expires_at"))
        if data.get("type") != SERVER_INVITE:
            self._cache.remember(code, None, expires_at, now)
            return Resolution(Outcome.UNKNOWN)

        server = Server.from_answer(data.get("guild"))
        with db.transaction(self._conn):
            self._servers.keep(server, now)
            self._cache.remember(code, server.server_id, expires_at, now)
            self._cache.forget_expired(now)
        return Resolution(Outcome.SERVER, server.server_id)


class GuildPreview:
    """Names a server known only by its id, with the integration's bot
    token (design Q4, check V3: Discover servers always have a preview)."""

    def __init__(self, conn: sqlite3.Connection, api: DiscordApi | None = None,
                 now: Callable[[], datetime] = UtcTime.now) -> None:
        self._conn = conn
        self._api = api or DiscordApi()
        self._now = now
        self._servers = ServerStore(conn)

    def name(self, server_id: str) -> Server | None:
        """The server, kept in dc_servers; None without a bot token, for an
        id with no preview, or when Discord can't be asked."""
        token = stored_secrets.get_secret(self._conn, config.BOT_TOKEN_SETTING).strip()
        if not token or not Server.is_id(server_id):
            return None

        try:
            answer = self._api.get(f"/guilds/{server_id}/preview", {"Authorization": f"Bot {token}"})
            if answer.status != http.HTTPStatus.OK:
                return None
            server = Server.from_answer(DiscordApi.decode(answer.body))
        except LookupFailed:
            return None

        self._servers.keep(server, self._now())
        return server


class BackgroundResolver:
    """Starts an invite lookup without waiting for it: the invite page
    asks which server it is for just before the child clicks Join
    (capture D1), so the join is usually decided from the cache. One
    lookup per code at a time in this process; each on its own connection."""

    def __init__(self, connect: Callable[[], sqlite3.Connection] = db.get_conn,
                 lookup: Callable[[sqlite3.Connection], InviteLookup] = InviteLookup,
                 start: Callable[[Callable[[], None]], None] | None = None) -> None:
        self._connect = connect
        self._lookup = lookup
        self._start = start or self._on_a_thread
        self._lock = threading.Lock()
        self._running: set[str] = set()

    def start(self, code: InviteCode) -> None:
        with self._lock:
            if code.value in self._running:
                return
            self._running.add(code.value)

        self._start(lambda: self._resolve(code))

    def _resolve(self, code: InviteCode) -> None:
        try:
            conn = self._connect()
            try:
                found = self._lookup(conn).resolve(code)
            finally:
                conn.close()
            if found.outcome is Outcome.FAILED:
                print(f"discord lookup failed: invite={code.masked()} {found.detail}", file=sys.stderr, flush=True)
        except Exception as exc:  # a background lookup must never take the helper down
            print(f"discord lookup error: invite={code.masked()} {type(exc).__name__}", file=sys.stderr, flush=True)
        finally:
            with self._lock:
                self._running.discard(code.value)

    @staticmethod
    def _on_a_thread(work: Callable[[], None]) -> None:
        threading.Thread(target=work, name="discord-invite-lookup", daemon=True).start()
