"""Integrations > Discord API (internal #140 step B4; dashboard/webapi loads
register() from every integration folder). The work is in admin.py.

The Client Secret and the bot token travel only in a request body, never
in a URL, and no answer carries either of them.
"""
from __future__ import annotations

from flask import jsonify
from webapi import context, payload, responses

from og_integrations.discord.admin import DiscordAdmin

PREFIX = "/integrations/discord"

# What an admin phone away from home may change (internal #247,
# dashboard/webapi/remote_policy.py): every write below.
REMOTE_OK = frozenset({
    "discord_set_enabled", "discord_person", "discord_approve_invite", "discord_approve_server",
    "discord_server_people", "discord_remove_server", "discord_decide", "discord_set_credentials",
    "discord_remove_credentials", "discord_set_bot_token", "discord_remove_bot_token", "discord_disconnect_account",
})
AT_HOME_ONLY: dict[str, str] = {}

_MAX_TEXT = 300
_MAX_SECRET = 100


def _admin() -> DiscordAdmin:
    return DiscordAdmin(context.conn())


def pending_requests(conn) -> int:
    """Kids' requests waiting, for the sidebar's mark (/meta)."""
    return DiscordAdmin(conn).pending_request_count()


def register(bp) -> None:
    @bp.get(PREFIX)
    def discord_view():
        return jsonify(_admin().view())

    @bp.put(PREFIX + "/enabled")
    def discord_set_enabled():
        body = payload.json_body()
        return responses.notice(_admin().set_enabled(body.flag("enabled")))

    @bp.put(PREFIX + "/people/<int:user_id>")
    def discord_person(user_id: int):
        body = payload.json_body()
        return responses.notice(_admin().update_person(user_id, body.flag("enabled")))

    @bp.delete(PREFIX + "/people/<int:user_id>/account")
    def discord_disconnect_account(user_id: int):
        return responses.notice(_admin().disconnect_account(user_id))

    @bp.post(PREFIX + "/servers/invite")
    def discord_approve_invite():
        body = payload.json_body()
        notice = _admin().approve_invite(body.text("invite", required=True, max_len=_MAX_TEXT),
                                         body.id_set("user_ids"))
        return responses.notice(notice, status=201)

    @bp.post(PREFIX + "/servers/<server_id>/approvals")
    def discord_approve_server(server_id: str):
        body = payload.json_body()
        return responses.notice(_admin().approve_server(server_id, body.id_set("user_ids")), status=201)

    @bp.put(PREFIX + "/servers/<server_id>/people")
    def discord_server_people(server_id: str):
        body = payload.json_body()
        return responses.notice(_admin().set_server_people(server_id, body.id_set("user_ids")))

    @bp.delete(PREFIX + "/servers/<server_id>")
    def discord_remove_server(server_id: str):
        return responses.notice(_admin().remove_server(server_id))

    @bp.post(PREFIX + "/requests/<int:log_id>/decision")
    def discord_decide(log_id: int):
        body = payload.json_body()
        return responses.notice(_admin().decide_request(log_id, body.choice("action", ("approve", "decline"))))

    @bp.put(PREFIX + "/credentials")
    def discord_set_credentials():
        body = payload.json_body()
        return responses.notice(_admin().set_credentials(
            body.text("client_id", required=True, max_len=_MAX_SECRET),
            body.text("client_secret", required=True, max_len=_MAX_SECRET)))

    @bp.delete(PREFIX + "/credentials")
    def discord_remove_credentials():
        return responses.notice(_admin().remove_credentials())

    @bp.put(PREFIX + "/bot-token")
    def discord_set_bot_token():
        body = payload.json_body()
        return responses.notice(_admin().set_bot_token(body.text("token", required=True, max_len=_MAX_SECRET)))

    @bp.delete(PREFIX + "/bot-token")
    def discord_remove_bot_token():
        return responses.notice(_admin().remove_bot_token())
