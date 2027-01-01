"""Integrations > Twitch API (internal #152 step B7; dashboard/webapi loads
register() from every integration folder). The work is in admin.py.

The Client ID and secret travel only in a request body, never in a URL,
and no answer carries either of them.
"""
from __future__ import annotations

from flask import jsonify, request

import plain_number
from services.result import ServiceError
from webapi import context, payload, responses

from og_integrations.twitch import admin, broadcast_admin

PREFIX = "/integrations/twitch"

# What an admin phone away from home may change (internal #247,
# dashboard/webapi/remote_policy.py): every write below.
REMOTE_OK = frozenset({
    "twitch_add_channel", "twitch_block", "twitch_broadcasts_approve", "twitch_broadcasts_refresh",
    "twitch_broadcasts_unapprove", "twitch_categories", "twitch_channel_access", "twitch_check_credentials",
    "twitch_decide", "twitch_decide_batch", "twitch_label_exceptions", "twitch_person", "twitch_person_labels",
    "twitch_remove_channel", "twitch_remove_credentials", "twitch_search_bonus", "twitch_set_credentials",
    "twitch_set_enabled", "twitch_settings", "twitch_unblock", "twitch_withdraw_exception",
})
AT_HOME_ONLY: dict[str, str] = {}


def _labels(body: payload.Body) -> list[str]:
    value = body.raw("labels")
    if not isinstance(value, list) or len(value) > 50 or not all(isinstance(v, str) and len(v) <= 64 for v in value):
        raise ServiceError("twitch.labels.unknown", "That isn't one of Twitch's labels.", field="labels")
    return value


def _cap(body: payload.Body) -> int | None:
    """The daily search cap; null is "No cap"."""
    if body.raw("search_cap") is None:
        return None
    return body.integer("search_cap", minimum=0, maximum=admin.MAX_SEARCH_CAP)


def _video_ids(body: payload.Body) -> list[str]:
    return body.text_list("video_ids", max_items=broadcast_admin.MAX_DECISION)


def _days() -> int | None:
    """?days=7 or 30; none, or not a number, is everything. Another
    number is refused by broadcast_admin.waiting()."""
    return plain_number.parse(request.args.get("days"))


def pending_requests(conn) -> int:
    """Kids' requests waiting, for the sidebar's mark (/meta)."""
    return admin.pending_request_count(conn)


def register(bp) -> None:
    @bp.get(PREFIX)
    def twitch_view():
        return jsonify(admin.view(context.conn()))

    @bp.put(PREFIX + "/credentials")
    def twitch_set_credentials():
        body = payload.json_body()
        return responses.notice(admin.set_credentials(
            context.conn(), body.text("client_id", required=True, max_len=100),
            body.text("client_secret", required=True, max_len=100),
        ))

    @bp.post(PREFIX + "/credentials/test")
    def twitch_check_credentials():
        return responses.notice(admin.check_connection(context.conn()))

    @bp.delete(PREFIX + "/credentials")
    def twitch_remove_credentials():
        return responses.notice(admin.remove_credentials(context.conn()))

    @bp.put(PREFIX + "/settings")
    def twitch_settings():
        body = payload.json_body()
        return responses.notice(admin.update_settings(
            context.conn(), body.integer("alert_streams"), body.integer("alert_days")))

    @bp.put(PREFIX + "/categories")
    def twitch_categories():
        body = payload.json_body()
        return responses.notice(admin.set_categories(context.conn(), body.id_set("unticked")))

    @bp.put(PREFIX + "/enabled")
    def twitch_set_enabled():
        body = payload.json_body()
        return responses.notice(admin.set_enabled(context.conn(), body.flag("enabled")))

    @bp.put(PREFIX + "/people/<int:user_id>")
    def twitch_person(user_id: int):
        body = payload.json_body()
        return responses.notice(admin.update_person(
            context.conn(), user_id, enabled=body.flag("enabled"), search_enabled=body.flag("search_enabled"),
            search_cap=_cap(body),
        ))

    @bp.put(PREFIX + "/people/<int:user_id>/labels")
    def twitch_person_labels(user_id: int):
        body = payload.json_body()
        return responses.notice(admin.set_person_labels(context.conn(), user_id, _labels(body)))

    @bp.post(PREFIX + "/people/<int:user_id>/search-bonus")
    def twitch_search_bonus(user_id: int):
        body = payload.json_body()
        return responses.notice(admin.add_search_bonus(context.conn(), user_id, body.integer("extra", minimum=1)))

    @bp.post(PREFIX + "/channels")
    def twitch_add_channel():
        body = payload.json_body()
        notice = admin.add_channel(context.conn(), body.text("channel", required=True, max_len=300), body.access())
        return responses.notice(notice, status=201)

    @bp.put(PREFIX + "/channels/<channel_id>/access")
    def twitch_channel_access(channel_id: str):
        body = payload.json_body()
        return responses.notice(admin.set_channel_access(context.conn(), channel_id, body.access()))

    @bp.put(PREFIX + "/channels/<channel_id>/exceptions/<int:user_id>")
    def twitch_label_exceptions(channel_id: str, user_id: int):
        body = payload.json_body()
        return responses.notice(admin.set_label_exceptions(context.conn(), channel_id, user_id, _labels(body)))

    @bp.delete(PREFIX + "/channels/<channel_id>")
    def twitch_remove_channel(channel_id: str):
        return responses.notice(admin.remove_channel(context.conn(), channel_id))

    @bp.get(PREFIX + "/categories")
    def twitch_search_categories():
        return jsonify(admin.search_categories(context.conn(), request.args.get("q", "")))

    @bp.post(PREFIX + "/blocked")
    def twitch_block():
        body = payload.json_body()
        if body.choice("kind", ("channel", "category")) == "channel":
            notice = admin.block_channel(context.conn(), text=body.text("channel", max_len=300),
                                         channel_id=body.text("channel_id", max_len=20))
        else:
            notice = admin.block_category(context.conn(), body.text("category_id", required=True, max_len=20),
                                          body.text("name", max_len=200))
        return responses.notice(notice, status=201)

    @bp.delete(PREFIX + "/blocked/<kind>/<target_id>")
    def twitch_unblock(kind: str, target_id: str):
        return responses.notice(admin.unblock(context.conn(), kind, target_id))

    @bp.post(PREFIX + "/requests/<int:request_id>/decision")
    def twitch_decide(request_id: int):
        body = payload.json_body()
        action = body.choice("action", ("approve_channel", "allow_stream", "approve_broadcast", "decline"))
        access = body.access() if body.raw("access") is not None else None
        return responses.notice(admin.decide_request(
            context.conn(), request_id, action, note=body.text("note", max_len=300), access=access,
            confirm_blocked=body.flag("confirm_blocked")))

    @bp.post(PREFIX + "/requests/batches/<batch_id>/decision")
    def twitch_decide_batch(batch_id: str):
        body = payload.json_body()
        return responses.notice(broadcast_admin.decide_batch(
            context.conn(), batch_id, body.text_list("video_ids", max_items=broadcast_admin.MAX_BATCH),
            note=body.text("note", max_len=300), confirm_blocked=body.flag("confirm_blocked")))

    @bp.delete(PREFIX + "/exceptions/<int:exception_id>")
    def twitch_withdraw_exception(exception_id: int):
        return responses.notice(admin.withdraw_exception(context.conn(), exception_id))

    # ---- past broadcasts (internal #332) ----

    @bp.get(PREFIX + "/channels/<channel_id>/broadcasts")
    def twitch_channel_broadcasts(channel_id: str):
        return jsonify(broadcast_admin.channel_broadcasts(context.conn(), channel_id))

    @bp.get(PREFIX + "/broadcasts")
    def twitch_broadcasts_waiting():
        return jsonify(broadcast_admin.waiting(context.conn(), channel_id=request.args.get("channel_id") or None,
                                               days=_days()))

    @bp.post(PREFIX + "/broadcasts/refresh")
    def twitch_broadcasts_refresh():
        body = payload.json_body()
        return responses.notice(broadcast_admin.refresh(context.conn(), body.text("channel_id", max_len=20) or None))

    @bp.post(PREFIX + "/broadcasts/approvals")
    def twitch_broadcasts_approve():
        body = payload.json_body()
        return responses.notice(broadcast_admin.approve(context.conn(), _video_ids(body),
                                                        confirm_blocked=body.flag("confirm_blocked")))

    @bp.post(PREFIX + "/broadcasts/approvals/remove")
    def twitch_broadcasts_unapprove():
        body = payload.json_body()
        return responses.notice(broadcast_admin.remove_approval(context.conn(), _video_ids(body)))
