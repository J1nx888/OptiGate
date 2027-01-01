"""A child's connected Discord account and the servers it is in (internal #140
step B6; design "Servers already joined (O3)", Q7).

The child connects from the Kids Dashboard on their own device
(kids_api.py): the box sends the browser to Discord's consent screen,
asking only `identify` (which account it is) and `guilds` (the servers
it is in), with a `state` bound to that device. Discord sends the browser
back with a code, which the box exchanges itself. The refresh token is
kept encrypted per person (dc_accounts), never logged, never in a backup
(backup.py). Once a day (controller.py) the box uses it for the server
list. Nothing here joins, leaves or reads messages.

The check sees only the account that was connected. Join control
(proxy.py) doesn't depend on it.
"""
from __future__ import annotations

import base64
import hashlib
import http
import json
import logging
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import db
import stored_secrets
from household_origins import HouseholdOrigins

from og_integrations.discord import config
from og_integrations.discord.lookup import DiscordApi, LookupFailed, Server, ServerStore, UtcTime

log = logging.getLogger("discord.accounts")

API_PREFIX = "/kids/api/v1/discord"
CONNECT_PATH = API_PREFIX + "/connect"
CALLBACK_PATH = API_PREFIX + "/connected"
# Discord answers at most this many servers per page; a user is in at
# most 200 (with Nitro), so two pages hold everyone's list.
_GUILDS_PAGE = 200
_GUILD_PAGES = 2


class AccountRefused(RuntimeError):
    """Discord no longer accepts this account's token, or refused the
    code: the child connects again."""


class OAuthApp:
    """The integration's Discord application as a parent registered it
    (Client ID and Secret on the admin page)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self.client_id = (db.get_setting(conn, config.CLIENT_ID_SETTING) or "").strip()
        self._secret = stored_secrets.get_secret(conn, config.CLIENT_SECRET_SETTING).strip()

    @property
    def ready(self) -> bool:
        return bool(self.client_id and self._secret)

    def redirect_uri(self) -> str:
        """The address entered at Discord (the application's OAuth2
        Redirects): the Kids Dashboard's own origin."""
        return HouseholdOrigins.for_household(self._conn).kids + CALLBACK_PATH

    def authorize_url(self, state: str) -> str:
        return config.OAUTH_AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code",
            "client_id": self.client_id,
            "scope": " ".join(config.OAUTH_SCOPES),
            "state": state,
            "redirect_uri": self.redirect_uri(),
            "prompt": "consent",
        })

    def basic_auth(self) -> dict[str, str]:
        pair = f"{self.client_id}:{self._secret}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(pair).decode("ascii")}


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str


class DiscordOAuth:
    """Discord's OAuth2 endpoints and the two reads a connected account
    is used for. A failure to reach Discord raises LookupFailed; a token
    or code Discord refuses, AccountRefused."""

    def __init__(self, app: OAuthApp, api: DiscordApi | None = None) -> None:
        self._app = app
        self._api = api or DiscordApi()

    def exchange(self, code: str) -> Tokens:
        return self._tokens({"grant_type": "authorization_code", "code": code,
                             "redirect_uri": self._app.redirect_uri()}, require_scopes=True)

    def refresh(self, refresh_token: str) -> Tokens:
        return self._tokens({"grant_type": "refresh_token", "refresh_token": refresh_token}, require_scopes=False)

    def revoke(self, refresh_token: str) -> bool:
        """Whether Discord confirmed the token is revoked."""
        answer = self._api.post_form("/oauth2/token/revoke",
                                     {"token": refresh_token, "token_type_hint": "refresh_token"},
                                     self._app.basic_auth())
        return answer.status == http.HTTPStatus.OK

    def account_name(self, access: str) -> tuple[str, str]:
        """(Discord user id, username) of the account."""
        found = self._read("/users/@me", access)
        user_id, name = str(found.get("id") or ""), str(found.get("username") or "")
        if not Server.is_id(user_id) or not name:
            raise LookupFailed("an unexpected account in Discord's answer")
        return user_id, name

    def servers(self, access: str) -> list[Server]:
        found: list[Server] = []
        after = "0"
        for _ in range(_GUILD_PAGES):
            page = self._read_list(f"/users/@me/guilds?limit={_GUILDS_PAGE}&after={after}", access)
            found.extend(Server.from_answer(guild) for guild in page)
            if len(page) < _GUILDS_PAGE:
                break
            after = found[-1].server_id
        return found

    def _tokens(self, form: dict[str, str], *, require_scopes: bool) -> Tokens:
        answer = self._api.post_form("/oauth2/token", form, self._app.basic_auth())
        if answer.status in (http.HTTPStatus.BAD_REQUEST, http.HTTPStatus.UNAUTHORIZED):
            raise AccountRefused("Discord refused the grant")
        if answer.status != http.HTTPStatus.OK:
            raise LookupFailed(f"Discord answered {answer.status}")

        found = DiscordApi.decode(answer.body)
        access, refresh = found.get("access_token"), found.get("refresh_token")
        if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
            raise LookupFailed("no tokens in Discord's answer")
        granted = set(str(found.get("scope") or "").split())
        if require_scopes and not set(config.OAUTH_SCOPES) <= granted:
            raise AccountRefused("not every scope was granted")
        return Tokens(access, refresh)

    def _get(self, path: str, access: str):
        answer = self._api.get(path, {"Authorization": f"Bearer {access}"})
        if answer.status == http.HTTPStatus.UNAUTHORIZED:
            raise AccountRefused("Discord refused the token")
        if answer.status != http.HTTPStatus.OK:
            raise LookupFailed(f"Discord answered {answer.status}")
        return answer.body

    def _read(self, path: str, access: str) -> dict[str, Any]:
        return DiscordApi.decode(self._get(path, access))

    def _read_list(self, path: str, access: str) -> list[Any]:
        try:
            found = json.loads(self._get(path, access))
        except ValueError:
            raise LookupFailed("Discord sent malformed JSON") from None
        if not isinstance(found, list):
            raise LookupFailed("Discord sent an unexpected answer")
        return found


class ConnectStates:
    """dc_connect_states: each connect's `state`, stored hashed, used once,
    and only by the device that started it."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def start(self, user_id: int, device_id: int, now: datetime) -> str | None:
        """A new state for this device, or None while it already has
        config.CONNECTS_PER_DEVICE on their way."""
        with db.transaction(self._conn):
            self._forget_old(now)
            live = self._conn.execute("SELECT COUNT(*) FROM dc_connect_states WHERE device_id = ?",
                                      (device_id,)).fetchone()[0]
            if live >= config.CONNECTS_PER_DEVICE:
                return None
            state = secrets.token_urlsafe(32)
            self._conn.execute(
                "INSERT INTO dc_connect_states (state_hash, user_id, device_id, created_at) VALUES (?, ?, ?, ?)",
                (self._hash(state), user_id, device_id, UtcTime.stamp(now)))
        return state

    def finish(self, state: str, device_id: int, now: datetime) -> int | None:
        """The person a state was started for, when it is this device's
        and still fresh. Used up either way."""
        with db.transaction(self._conn):
            self._forget_old(now)
            row = self._conn.execute("SELECT user_id, device_id FROM dc_connect_states WHERE state_hash = ?",
                                     (self._hash(state),)).fetchone()
            if row is None:
                return None
            self._conn.execute("DELETE FROM dc_connect_states WHERE state_hash = ?", (self._hash(state),))
        return row["user_id"] if row["device_id"] == device_id else None

    def _forget_old(self, now: datetime) -> None:
        self._conn.execute("DELETE FROM dc_connect_states WHERE created_at < ?",
                           (UtcTime.stamp(now - config.CONNECT_KEEP),))

    @staticmethod
    def _hash(state: str) -> str:
        return hashlib.sha256(state.encode("utf-8")).hexdigest()


class Memberships:
    """dc_memberships: the servers a connected account was last seen in,
    and since when one was left."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(self, user_id: int, servers: list[Server], now: datetime) -> None:
        stamp = UtcTime.stamp(now)
        store = ServerStore(self._conn)
        seen = set()
        for server in servers:
            store.keep(server, now)
            seen.add(server.server_id)
            self._conn.execute(
                "INSERT INTO dc_memberships (user_id, server_id, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (user_id, server_id) DO UPDATE SET last_seen_at = excluded.last_seen_at, "
                "gone_since = NULL, first_seen_at = CASE WHEN dc_memberships.gone_since IS NULL "
                "THEN dc_memberships.first_seen_at ELSE excluded.first_seen_at END",
                (user_id, server.server_id, stamp, stamp))
        for row in self._conn.execute("SELECT server_id FROM dc_memberships WHERE user_id = ? AND gone_since IS NULL",
                                      (user_id,)).fetchall():
            if row["server_id"] not in seen:
                self._conn.execute("UPDATE dc_memberships SET gone_since = ? WHERE user_id = ? AND server_id = ?",
                                   (stamp, user_id, row["server_id"]))

    def forget(self, user_id: int) -> None:
        self._conn.execute("DELETE FROM dc_memberships WHERE user_id = ?", (user_id,))


class Accounts:
    """dc_accounts: one connected Discord account per person."""

    def __init__(self, conn: sqlite3.Connection, api: DiscordApi | None = None) -> None:
        self._conn = conn
        self._app = OAuthApp(conn)
        self._oauth = DiscordOAuth(self._app, api)
        self._memberships = Memberships(conn)

    @property
    def app(self) -> OAuthApp:
        return self._app

    def get(self, user_id: int | None) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM dc_accounts WHERE user_id = ?", (user_id,)).fetchone()

    def connect(self, user_id: int, code: str, now: datetime) -> None:
        """Exchanges the code Discord sent the child's browser back with,
        names the account and reads its servers at once. Raises
        AccountRefused or LookupFailed; nothing is kept then."""
        tokens = self._oauth.exchange(code)
        discord_id, name = self._oauth.account_name(tokens.access)
        servers = self._oauth.servers(tokens.access)
        stamp = UtcTime.stamp(now)
        previous = self.get(user_id)
        with db.transaction(self._conn):
            # Another account's servers must not show under this one.
            if previous is not None and previous["discord_user_id"] != discord_id:
                self._memberships.forget(user_id)
            self._conn.execute(
                "INSERT INTO dc_accounts (user_id, discord_user_id, discord_name, refresh_token, connected_at, "
                "checked_at, reconnect_needed) VALUES (?, ?, ?, ?, ?, ?, 0) "
                "ON CONFLICT (user_id) DO UPDATE SET discord_user_id = excluded.discord_user_id, "
                "discord_name = excluded.discord_name, refresh_token = excluded.refresh_token, "
                "connected_at = excluded.connected_at, checked_at = excluded.checked_at, reconnect_needed = 0",
                (user_id, discord_id, name, self._protect(tokens.refresh), stamp, stamp))
            self._memberships.record(user_id, servers, now)

    def check(self, user_id: int, now: datetime) -> bool:
        """Reads the account's servers again. False when Discord no longer
        accepts the token: it is marked "reconnect needed". Raises
        LookupFailed when Discord can't be reached."""
        account = self.get(user_id)
        if account is None or account["reconnect_needed"]:
            return False
        try:
            tokens = self._oauth.refresh(self._reveal(account["refresh_token"]))
        except AccountRefused:
            self._mark_reconnect(user_id, now)
            return False

        # Discord replaces the refresh token: keep the new one before
        # anything else can fail.
        with db.transaction(self._conn):
            self._conn.execute("UPDATE dc_accounts SET refresh_token = ? WHERE user_id = ?",
                               (self._protect(tokens.refresh), user_id))
        try:
            servers = self._oauth.servers(tokens.access)
        except AccountRefused:
            self._mark_reconnect(user_id, now)
            return False
        with db.transaction(self._conn):
            self._memberships.record(user_id, servers, now)
            self._conn.execute("UPDATE dc_accounts SET checked_at = ? WHERE user_id = ?", (UtcTime.stamp(now), user_id))
        return True

    def disconnect(self, user_id: int) -> bool | None:
        """Revokes the token at Discord and forgets the account and its
        servers. None: nothing was connected. False: Discord couldn't be
        told, but the box forgot it anyway."""
        account = self.get(user_id)
        if account is None:
            return None
        revoked = False
        try:
            revoked = self._oauth.revoke(self._reveal(account["refresh_token"]))
        except (LookupFailed, stored_secrets.StoredSecretError) as exc:
            log.warning("Discord account revoke failed (%s)", type(exc).__name__)
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM dc_accounts WHERE user_id = ?", (user_id,))
            self._memberships.forget(user_id)
        return revoked

    def due(self, now: datetime, people: set[int]) -> list[int]:
        """The switched-on people whose list is a day old, oldest first."""
        cutoff = UtcTime.stamp(now - config.CHECK_EVERY)
        return [row["user_id"] for row in self._conn.execute(
            "SELECT user_id FROM dc_accounts WHERE reconnect_needed = 0 AND (checked_at IS NULL OR checked_at < ?) "
            "ORDER BY checked_at", (cutoff,)) if row["user_id"] in people]

    def _mark_reconnect(self, user_id: int, now: datetime) -> None:
        with db.transaction(self._conn):
            self._conn.execute("UPDATE dc_accounts SET reconnect_needed = 1, checked_at = ? WHERE user_id = ?",
                               (UtcTime.stamp(now), user_id))

    @staticmethod
    def _protect(token: str) -> str:
        return stored_secrets.protect(config.REFRESH_TOKEN_SECRET, token)

    @staticmethod
    def _reveal(stored: str) -> str:
        return stored_secrets.reveal(config.REFRESH_TOKEN_SECRET, stored)
