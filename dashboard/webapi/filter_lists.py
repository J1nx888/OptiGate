"""Filter lists API (docs/features/filter-lists.md)."""
from __future__ import annotations

from flask import jsonify

from filter_lists import NAME_MAX_LENGTH, REWRITE_SCOPES, URL_MAX_LENGTH
from services import filter_lists
from webapi import context, payload, responses
from webapi.errors import ApiError


def register(bp) -> None:
    @bp.get("/filter-lists")
    def get_filter_lists():
        return jsonify(filter_lists.FilterLists(context.conn()).view())

    @bp.post("/filter-lists")
    def post_filter_list():
        body = payload.json_body()
        notice = filter_lists.FilterLists(context.conn()).add(
            body.text("name", required=True, max_len=NAME_MAX_LENGTH),
            body.text("url", required=True, max_len=URL_MAX_LENGTH),
            body.flag("allowlist"),
        )
        return responses.notice(notice, status=201)

    @bp.patch("/filter-lists/<int:list_id>")
    def patch_filter_list(list_id: int):
        body = payload.json_body()
        enabled = body.flag("enabled", required=True)
        return responses.notice(filter_lists.FilterLists(context.conn()).set_enabled(list_id, enabled))

    @bp.delete("/filter-lists/<int:list_id>")
    def delete_filter_list(list_id: int):
        return responses.notice(filter_lists.FilterLists(context.conn()).delete(list_id))

    @bp.put("/filter-lists/rewrite-scope")
    def put_filter_lists_rewrite_scope():
        scope = payload.json_body().choice("scope", REWRITE_SCOPES)
        return responses.notice(filter_lists.FilterLists(context.conn()).set_rewrite_scope(scope))

    @bp.post("/filter-lists/update")
    def post_filter_lists_update():
        payload.json_body()
        return responses.notice(filter_lists.FilterLists(context.conn()).update_now())

    @bp.get("/filter-lists/rules")
    def get_filter_list_rules():
        return jsonify(filter_lists.LocalRulesEditor(context.conn()).view())

    @bp.post("/filter-lists/rules/check")
    def post_filter_list_rules_check():
        body = payload.json_body()
        list_id = body.integer("list_id", required=False, minimum=1)
        return jsonify(filter_lists.LocalRulesEditor(context.conn()).check(_rules_text(body), list_id))

    @bp.put("/filter-lists/<int:list_id>/rules")
    def put_filter_list_rules(list_id: int):
        text = _rules_text(payload.json_body())
        notice, check = filter_lists.LocalRulesEditor(context.conn()).save(list_id, text)
        return responses.notice(notice, check=check)


def _rules_text(body: payload.Body) -> str:
    """The request's rules_text exactly as typed (its line numbers are the check's). A request without it is
    refused, so a malformed one can't empty a list (an empty text is a real save: no rules)."""
    text = body.optional_text("rules_text", strip=False)
    if text is None:
        raise ApiError(
            400, "validation.required", "rules_text is required.", params={"field": "rules_text"}, field="rules_text",
        )
    return text
