"""Integrations API: the first page (internal #771), switching integrations on
and off (internal #172), and Crunchyroll show approvals across users
(the internal planning notes)."""
from __future__ import annotations

from flask import jsonify

from services import integrations
from services.integrations_overview import IntegrationsOverview
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/integrations")
    def integrations_overview():
        return jsonify(IntegrationsOverview(context.conn()).to_json())

    @bp.put("/integrations/<key>/enabled")
    def integration_set_enabled(key: str):
        body = payload.json_body()
        return responses.notice(integrations.set_enabled(context.conn(), key, body.flag("enabled")))

    @bp.put("/integrations/<key>/people/<int:user_id>")
    def integration_set_person(key: str, user_id: int):
        body = payload.json_body()
        return responses.notice(integrations.set_person(context.conn(), key, user_id, body.flag("enabled")))

    @bp.get("/integrations/crunchyroll")
    def crunchyroll():
        return jsonify(integrations.crunchyroll_view(context.conn()))

    @bp.post("/integrations/crunchyroll/approvals")
    def crunchyroll_approve():
        body = payload.json_body()
        notice = integrations.approve_for_users(
            context.conn(), sorted(body.id_set("user_ids")),
            existing_series_id=body.text("existing_series_id", max_len=64),
            url=body.text("url", max_len=500), name=body.text("name", max_len=200),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/integrations/crunchyroll/shows/<series_id>")
    def crunchyroll_remove_all(series_id: str):
        return responses.notice(integrations.remove_from_all(context.conn(), series_id))

    @bp.delete("/integrations/crunchyroll/shows/<series_id>/users/<int:user_id>")
    def crunchyroll_remove_one(series_id: str, user_id: int):
        return responses.notice(integrations.remove_from_one(context.conn(), series_id, user_id))

    @bp.post("/integrations/crunchyroll/unwatched/keep")
    def crunchyroll_keep_unwatched():
        body = payload.json_body()
        return responses.notice(integrations.keep_unwatched_show(
            context.conn(), body.text("target_id", required=True, max_len=64),
        ))
