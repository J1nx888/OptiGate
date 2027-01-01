"""Integrations > Amazon Kindle API (internal #612 step B4; dashboard/webapi
loads register() from every integration folder). The work is in admin.py.
"""
from __future__ import annotations

from flask import jsonify
from webapi import context, payload, responses

from og_integrations.kindle.admin import KindleAdmin
from og_integrations.kindle.links import BookTitle

PREFIX = "/integrations/kindle"

# What an admin phone away from home may change (internal #247,
# dashboard/webapi/remote_policy.py): every write below.
REMOTE_OK = frozenset({
    "kindle_set_enabled", "kindle_person", "kindle_read_link", "kindle_add_book", "kindle_edit_book",
    "kindle_remove_book", "kindle_decide",
})
AT_HOME_ONLY: dict[str, str] = {}

_MAX_LINK = 2000


def _admin() -> KindleAdmin:
    return KindleAdmin(context.conn())


def pending_requests(conn) -> int:
    """Kids' requests waiting, for the sidebar's mark (/meta)."""
    return KindleAdmin(conn).pending_request_count()


def register(bp) -> None:
    @bp.get(PREFIX)
    def kindle_view():
        return jsonify(_admin().view())

    @bp.put(PREFIX + "/enabled")
    def kindle_set_enabled():
        body = payload.json_body()
        return responses.notice(_admin().set_enabled(body.flag("enabled", required=True)))

    @bp.put(PREFIX + "/people/<int:user_id>")
    def kindle_person(user_id: int):
        body = payload.json_body()
        return responses.notice(_admin().update_person(user_id, body.flag("enabled", required=True)))

    # A POST so the link is never in a URL. Changes nothing.
    @bp.post(PREFIX + "/link")
    def kindle_read_link():
        body = payload.json_body()
        return jsonify(_admin().read_link(body.text("link", required=True, max_len=_MAX_LINK)))

    @bp.post(PREFIX + "/books")
    def kindle_add_book():
        body = payload.json_body()
        notice = _admin().add_book(
            body.text("link", required=True, max_len=_MAX_LINK),
            body.text("title", max_len=BookTitle.MAX_LENGTH), body.id_set("user_ids"))
        return responses.notice(notice, status=201)

    @bp.put(PREFIX + "/books/<asin>")
    def kindle_edit_book(asin: str):
        body = payload.json_body()
        return responses.notice(_admin().edit_book(
            asin, body.text("title", max_len=BookTitle.MAX_LENGTH), body.id_set("user_ids")))

    @bp.delete(PREFIX + "/books/<asin>")
    def kindle_remove_book(asin: str):
        return responses.notice(_admin().remove_book(asin))

    @bp.post(PREFIX + "/requests/<int:log_id>/decision")
    def kindle_decide(log_id: int):
        body = payload.json_body()
        return responses.notice(_admin().decide_request(
            log_id, body.choice("action", ("approve", "decline")), body.text("title", max_len=BookTitle.MAX_LENGTH)))
