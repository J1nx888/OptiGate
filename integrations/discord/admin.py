"""Integrations > Discord (internal #140 step B4; design "Admin page", mockup
approved 2026-11-27). The service behind webapi.py; loaded by the
dashboard only.

The household switch, who Discord is on for (with each person's devices
OptiGate can't check), the approved servers and who each is approved for
(per person, design Q2), approving a server by pasting an invite, kids'
requests, and the credentials: the application's Client ID and secret
(for connected accounts, step B6) and its bot token (to name a server
known by its id, check V3).

The secret and the bot token are write-only: stored encrypted
(stored_secrets), never returned, never put in a message. Lookups on
Discord happen before the write transaction, so a slow Discord never
holds the database lock.
"""
from __future__ import annotations

import http
import logging
import re
import sqlite3
from collections import defaultdict
from urllib.parse import urlsplit

import db
import integration_registry as registry
import integration_switch as switch
import stored_secrets
import system_events
from services.admin import display_name as admin_name
from services.dns_apply import apply_note
from services.person_devices import PersonDevices
from services.result import Notice, ServiceError, chain, not_found
from services.timefmt import iso_utc

from og_integrations.discord import config
from og_integrations.discord.accounts import Accounts, OAuthApp
from og_integrations.discord.decision import PREVIEW_NOT_APPROVED, SERVER_NOT_APPROVED
from og_integrations.discord.lookup import (
    DiscordApi, GuildPreview, InviteCode, InviteLookup, LookupFailed, Outcome, Server, UtcTime,
)

log = logging.getLogger("discord.admin")

KEY = "discord"
_INVITE_HOSTS = {"discord.gg", "www.discord.gg", "discord.com", "www.discord.com", "discordapp.com",
                 "www.discordapp.com"}
_CLIENT_ID = re.compile(r"[0-9]{17,20}")
_CLIENT_SECRET = re.compile(r"[A-Za-z0-9_-]{20,64}")
_BOT_TOKEN = re.compile(r"[A-Za-z0-9_.-]{50,100}")

class KidAsks:
    """Kids' asks for a refused Discord server (design Q5). An ask is the
    Report's own request mark on the refused join's access_log row (step
    B5), so the page lists the same asks the Report does, and an answer
    here answers it there too."""

    _SELECT = (
        "SELECT l.id, l.user_id, l.device_id, l.series_id, l.series_name, l.approval_requested_at, "
        "u.display_name AS user_name, COALESCE(d.label, d.mac_address) AS device_name, "
        "COALESCE(s.age_restricted, 0) AS age_restricted "
        "FROM access_log l LEFT JOIN users u ON u.id = l.user_id LEFT JOIN devices d ON d.id = l.device_id "
        "LEFT JOIN dc_servers s ON s.server_id = l.series_id "
        "WHERE l.approval_requested_at IS NOT NULL AND l.reason IN (?, ?)"
    )
    _REASONS = (SERVER_NOT_APPROVED, PREVIEW_NOT_APPROVED)

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def waiting(self) -> list[sqlite3.Row]:
        return self._conn.execute(self._SELECT + " ORDER BY l.approval_requested_at DESC", self._REASONS).fetchall()

    def count(self) -> int:
        return len(self.waiting())

    def get(self, log_id: int) -> sqlite3.Row | None:
        return self._conn.execute(self._SELECT + " AND l.id = ?", (*self._REASONS, log_id)).fetchone()

    def is_discords(self, log_id: int) -> bool:
        return self._conn.execute("SELECT 1 FROM access_log WHERE id = ? AND reason IN (?, ?)",
                                  (log_id, *self._REASONS)).fetchone() is not None


class InviteText:
    """An invite as a parent pastes it: a discord.gg or discord.com/invite
    link, or the bare code."""

    @staticmethod
    def code(text: str) -> InviteCode | None:
        text = (text or "").strip()
        if "/" not in text:
            return InviteCode.parse(text)

        try:
            parts = urlsplit(text if "//" in text else f"https://{text}")
        except ValueError:
            return None
        if (parts.hostname or "").lower() not in _INVITE_HOSTS:
            return None

        path = [part for part in parts.path.split("/") if part]
        if len(path) == 1 and parts.hostname.lower().endswith("discord.gg"):
            return InviteCode.parse(path[0])
        if len(path) == 2 and path[0] == "invite":
            return InviteCode.parse(path[1])
        return None


class DiscordAdmin:
    """Integrations > Discord for one database connection."""

    def __init__(self, conn: sqlite3.Connection, api: DiscordApi | None = None) -> None:
        self._conn = conn
        self._api = api or DiscordApi()

    # ---- the page ----

    def view(self) -> dict:
        return {
            "enabled": registry.enabled(self._conn, KEY),
            # Never the values: only whether they are there.
            "credentials_set": self._credentials_set(),
            "bot_token_set": bool(stored_secrets.get_secret(self._conn, config.BOT_TOKEN_SETTING).strip()),
            # Entered at Discord as the application's OAuth2 redirect.
            "redirect_uri": OAuthApp(self._conn).redirect_uri(),
            "people": self._people(),
            "servers": self._servers(),
            "requests": self._requests(),
        }

    def pending_request_count(self) -> int:
        """Requests waiting for a parent; 0 while Discord is off."""
        if not registry.enabled(self._conn, KEY):
            return 0
        return KidAsks(self._conn).count()

    def _credentials_set(self) -> bool:
        client_id = (db.get_setting(self._conn, config.CLIENT_ID_SETTING) or "").strip()
        return bool(client_id and stored_secrets.get_secret(self._conn, config.CLIENT_SECRET_SETTING).strip())

    def _people(self) -> list[dict]:
        on = {row["id"] for row in self._conn.execute(registry.get(KEY).people_sql)}
        approved = dict(self._conn.execute("SELECT user_id, COUNT(*) FROM dc_approvals GROUP BY user_id").fetchall())
        devices = PersonDevices(self._conn).by_user()

        accounts = {row["user_id"]: row for row in self._conn.execute("SELECT * FROM dc_accounts")}
        servers_in = self._servers_in()

        return [
            {"id": user["id"], "display_name": user["display_name"], "enabled": user["id"] in on,
             "approved_servers": approved.get(user["id"], 0), "devices": devices[user["id"]],
             "account": self._account_json(accounts.get(user["id"])), "servers_in": servers_in[user["id"]]}
            for user in self._conn.execute("SELECT id, display_name FROM users ORDER BY display_name COLLATE NOCASE")
        ]

    @staticmethod
    def _account_json(account: sqlite3.Row | None) -> dict | None:
        """Which Discord account a child connected; never its token."""
        if account is None:
            return None
        return {"name": account["discord_name"], "connected_at": iso_utc(account["connected_at"]),
                "checked_at": iso_utc(account["checked_at"]),
                "reconnect_needed": bool(account["reconnect_needed"])}

    def _servers_in(self) -> dict[int, list[dict]]:
        """The servers each connected account was seen in, with whether
        each is approved for that person: in and approved, in but not
        approved, or left (gone_since)."""
        found: dict[int, list[dict]] = defaultdict(list)
        for row in self._conn.execute(
            "SELECT m.user_id, m.server_id, m.first_seen_at, m.gone_since, s.name, s.icon, s.age_restricted, "
            "a.user_id IS NOT NULL AS approved "
            "FROM dc_memberships m LEFT JOIN dc_servers s ON s.server_id = m.server_id "
            "LEFT JOIN dc_approvals a ON a.user_id = m.user_id AND a.server_id = m.server_id "
            "ORDER BY s.name COLLATE NOCASE, m.server_id"
        ):
            found[row["user_id"]].append({
                "server_id": row["server_id"], "name": row["name"] or None, "icon": row["icon"],
                "age_restricted": bool(row["age_restricted"]), "approved": bool(row["approved"]),
                "first_seen_at": iso_utc(row["first_seen_at"]), "gone_since": iso_utc(row["gone_since"]),
            })
        return found

    def _servers(self) -> list[dict]:
        people: dict[str, list[dict]] = defaultdict(list)
        for row in self._conn.execute(
            "SELECT a.server_id, u.id, u.display_name FROM dc_approvals a JOIN users u ON u.id = a.user_id "
            "ORDER BY u.display_name COLLATE NOCASE"
        ):
            people[row["server_id"]].append({"id": row["id"], "display_name": row["display_name"]})

        return [
            {"server_id": row["server_id"], "name": row["name"] or None, "icon": row["icon"],
             "age_restricted": bool(row["age_restricted"]), "people": people[row["server_id"]]}
            for row in self._conn.execute(
                "SELECT * FROM dc_servers WHERE server_id IN (SELECT server_id FROM dc_approvals) "
                "ORDER BY name COLLATE NOCASE, server_id")
        ]

    def _requests(self) -> list[dict]:
        return [
            {
                "id": r["id"], "server_id": r["series_id"], "name": r["series_name"] or None,
                "age_restricted": bool(r["age_restricted"]), "asked_at": iso_utc(r["approval_requested_at"]),
                "requester": {"user_id": r["user_id"], "device_id": r["device_id"],
                              "name": r["user_name"] or r["device_name"] or "?"},
            }
            for r in KidAsks(self._conn).waiting()
        ]

    # ---- the switches ----

    def set_enabled(self, enabled: bool) -> Notice:
        """The household switch. Join control needs no credentials (the
        invite lookup needs no login). Off removes the site's domain row
        and its DNS rules, so nothing about Discord differs from an install
        without it; approvals and who is switched on are kept."""
        was = registry.enabled(self._conn, KEY)
        with db.transaction(self._conn):
            switch.set_enabled(self._conn, KEY, enabled)
            if was != enabled:
                system_events.log_event(self._conn, "integrations", "info",
                                        f"Discord integration switched {'on' if enabled else 'off'} "
                                        f"by {admin_name(self._conn)}.")
        if enabled:
            notice = Notice("discord.enable.on",
                            "Discord integration is on. Switch it on for the people whose servers you approve.")
        else:
            notice = Notice("discord.enable.off",
                            "Discord integration is off. Nothing about Discord is changed for anyone; "
                            "approvals are kept.")
        return chain(notice, [apply_note(self._conn)])

    def update_person(self, user_id: int, enabled: bool) -> Notice:
        user = self._person(user_id)
        self._require_enabled()
        was = registry.enabled_for_user(self._conn, KEY, user_id)
        with db.transaction(self._conn):
            switch.set_person(self._conn, KEY, user_id, enabled)
            if was != enabled:
                system_events.log_event(
                    self._conn, "integrations", "info",
                    f"Discord integration switched {'on' if enabled else 'off'} for {user['username']} "
                    f"by {admin_name(self._conn)}.",
                )
        return chain(Notice("discord.person.saved", "Saved Discord settings for {name}.",
                            {"name": user["display_name"]}), [apply_note(self._conn)])

    # ---- approvals ----

    def approve_invite(self, text: str, user_ids: set[int]) -> Notice:
        """Approve the server a pasted invite is for, for these people,
        before they try it."""
        code = InviteText.code(text)
        if code is None:
            raise ServiceError("discord.invite.bad", "That isn't a Discord invite link.", field="invite")

        self._require_people(user_ids)
        found = InviteLookup(self._conn, self._api).resolve(code)
        if found.outcome is Outcome.FAILED:
            raise ServiceError("discord.invite.unreachable", "Couldn't check the invite with Discord. Try again in "
                               "a minute.", status=502)
        if found.outcome is Outcome.UNKNOWN:
            raise ServiceError("discord.invite.unknown", "Discord doesn't know that invite. It may have expired.",
                               field="invite")
        return self._approve(found.server_id, user_ids)

    def approve_server(self, server_id: str, user_ids: set[int]) -> Notice:
        """Approve a server known by its id (a request, a refused join),
        naming it with the bot token if OptiGate doesn't know it yet."""
        if not Server.is_id(server_id):
            raise not_found("discord.server.not_found", "That server no longer exists.")

        self._require_people(user_ids)
        if self._server(server_id) is None:
            named = GuildPreview(self._conn, self._api).name(server_id)
            if named is None:
                self._conn.execute(
                    "INSERT OR IGNORE INTO dc_servers (server_id, name, first_seen_at) VALUES (?, '', ?)",
                    (server_id, UtcTime.stamp(UtcTime.now())))
        return self._approve(server_id, user_ids)

    def set_server_people(self, server_id: str, user_ids: set[int]) -> Notice:
        """"Change who": exactly these people; none removes the approval."""
        server = self._server(server_id)
        if server is None:
            raise not_found("discord.server.not_found", "That server no longer exists.")
        if not user_ids:
            return self.remove_server(server_id)

        self._require_people(user_ids)
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM dc_approvals WHERE server_id = ?", (server_id,))
            self._insert_approvals(server_id, user_ids)
        return Notice("discord.server.people_saved", "Saved who {title} is approved for.",
                      {"title": self._title(server)})

    def remove_server(self, server_id: str) -> Notice:
        server = self._server(server_id)
        if server is None:
            raise not_found("discord.server.not_found", "That server no longer exists.")

        self._conn.execute("DELETE FROM dc_approvals WHERE server_id = ?", (server_id,))
        return Notice("discord.server.removed",
                      "Removed the approval for {title}. Anyone already in it stays; new joins are refused.",
                      {"title": self._title(server)})

    def _approve(self, server_id: str, user_ids: set[int]) -> Notice:
        with db.transaction(self._conn):
            self._insert_approvals(server_id, user_ids)
            names = [row["display_name"] for row in self._conn.execute(
                f"SELECT display_name FROM users WHERE id IN ({','.join('?' * len(user_ids))}) "
                "ORDER BY display_name COLLATE NOCASE", tuple(user_ids))]
        return Notice("discord.server.approved", "Approved {title} for {names}.",
                      {"title": self._title(self._server(server_id)), "names": ", ".join(names)})

    def _insert_approvals(self, server_id: str, user_ids: set[int]) -> None:
        stamp, who = UtcTime.stamp(UtcTime.now()), admin_name(self._conn)
        self._conn.executemany(
            "INSERT OR IGNORE INTO dc_approvals (user_id, server_id, approved_by, approved_at) VALUES (?, ?, ?, ?)",
            [(user_id, server_id, who, stamp) for user_id in sorted(user_ids)])

    # ---- requests ----

    def decide_request(self, log_id: int, action: str) -> Notice:
        """Approve the server for the child who asked, or decline: the
        Report's own Approve and Dismiss on the ask's row. Approving never
        joins for them: they try the invite again."""
        # Imported here: the Report loads report_approve.py, which loads this.
        from services import report

        ask = KidAsks(self._conn).get(log_id)
        if ask is None:
            if KidAsks(self._conn).is_discords(log_id):
                raise ServiceError("discord.request.already_decided", "That request was already answered.",
                                   status=409)
            raise not_found("discord.request.not_found", "That request no longer exists.")
        if action == "decline":
            report.dismiss_request(self._conn, log_id)
            return Notice("discord.request.declined", "Declined {title}.",
                          {"title": ask["series_name"] or f"Server {ask['series_id']}"})
        if action != "approve" or ask["user_id"] is None:
            raise ServiceError("discord.request.bad_action", "That isn't a way to answer this request.",
                               field="action")
        return report.approve(self._conn, log_id, "user").notice

    # ---- credentials ----

    def set_credentials(self, client_id: str, secret: str) -> Notice:
        """The application's Client ID and secret, for connected accounts
        (step B6). Checked when a child connects."""
        client_id, secret = client_id.strip(), secret.strip()
        if not _CLIENT_ID.fullmatch(client_id):
            raise ServiceError("discord.credentials.bad_client_id", "That doesn't look like a Discord Client ID.",
                               field="client_id")
        if not _CLIENT_SECRET.fullmatch(secret):
            raise ServiceError("discord.credentials.bad_secret", "That doesn't look like a Discord Client Secret.",
                               field="client_secret")

        self._store_secret(config.CLIENT_SECRET_SETTING, secret)
        db.set_setting(self._conn, config.CLIENT_ID_SETTING, client_id)
        return Notice("discord.credentials.saved", "Client ID and secret saved.")

    def remove_credentials(self) -> Notice:
        self._conn.execute("DELETE FROM settings WHERE key IN (?, ?)",
                           (config.CLIENT_ID_SETTING, config.CLIENT_SECRET_SETTING))
        return Notice("discord.credentials.removed", "Client ID and secret removed.")

    def disconnect_account(self, user_id: int) -> Notice:
        """Revokes the child's connected account at Discord and forgets it
        and the servers it was seen in."""
        revoked = Accounts(self._conn, self._api).disconnect(user_id)
        if revoked is None:
            raise not_found("discord.account.not_connected", "No Discord account is connected for that person.")
        if not revoked:
            return Notice("discord.account.disconnected_unconfirmed",
                          "Disconnected here. Discord couldn't confirm it; the child can also remove OptiGate "
                          "under Authorized Apps in Discord's settings.")
        return Notice("discord.account.disconnected", "Discord account disconnected.")

    def set_bot_token(self, token: str) -> Notice:
        """The bot token, checked with Discord before it is kept."""
        token = token.strip()
        if not _BOT_TOKEN.fullmatch(token):
            raise ServiceError("discord.bot_token.bad", "That doesn't look like a Discord bot token.", field="token")

        try:
            answer = self._api.get("/users/@me", {"Authorization": f"Bot {token}"})
        except LookupFailed:
            raise ServiceError("discord.unreachable", "Couldn't reach Discord. Try again in a minute.",
                               status=502) from None
        if answer.status in (http.HTTPStatus.UNAUTHORIZED, http.HTTPStatus.FORBIDDEN):
            raise ServiceError("discord.bot_token.rejected",
                               "Discord rejected that bot token. Copy a new one from the Bot page of your "
                               "application.", field="token")
        if answer.status != http.HTTPStatus.OK:
            raise ServiceError("discord.unreachable", "Couldn't reach Discord. Try again in a minute.", status=502)

        self._store_secret(config.BOT_TOKEN_SETTING, token)
        return Notice("discord.bot_token.saved", "Bot token saved and checked.")

    def remove_bot_token(self) -> Notice:
        self._conn.execute("DELETE FROM settings WHERE key = ?", (config.BOT_TOKEN_SETTING,))
        return Notice("discord.bot_token.removed",
                      "Bot token removed. Servers known only by their id are shown by the id.")

    def _store_secret(self, name: str, value: str) -> None:
        try:
            stored_secrets.set_secret(self._conn, name, value)
        except stored_secrets.StoredSecretError as exc:
            # Never stored readable instead (internal #176).
            log.error("a Discord secret could not be encrypted: %s", type(exc).__name__)
            raise ServiceError(
                "discord.credentials.cannot_store",
                "The secret can't be stored safely on this install right now, so it wasn't saved. "
                "The dashboard container's log says why.", status=500,
            ) from None

    # ---- helpers ----

    def _person(self, user_id: int) -> sqlite3.Row:
        user = self._conn.execute("SELECT id, username, display_name FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise not_found("discord.person.not_found", "That person no longer exists.")
        return user

    def _require_people(self, user_ids: set[int]) -> None:
        if not user_ids:
            raise ServiceError("discord.access.required", "Choose who this is approved for.", field="user_ids")
        known = {row[0] for row in self._conn.execute(
            f"SELECT id FROM users WHERE id IN ({','.join('?' * len(user_ids))})", tuple(user_ids))}
        if known != user_ids:
            raise not_found("discord.person.not_found", "That person no longer exists.")

    def _require_enabled(self) -> None:
        if not registry.enabled(self._conn, KEY):
            raise ServiceError("discord.disabled", "Turn on Discord integration first.", status=409)

    def _server(self, server_id: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM dc_servers WHERE server_id = ?", (server_id,)).fetchone()

    @staticmethod
    def _title(server: sqlite3.Row) -> str:
        return server["name"] or f"Server {server['server_id']}"
