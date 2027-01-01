"""Blocked services API (docs/features/blocked-services.md)."""
from __future__ import annotations

from flask import jsonify

from services.blocked_services import BlockedServices
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/blocked-services")
    def get_blocked_services():
        return jsonify(BlockedServices(context.conn()).view())

    @bp.patch("/blocked-services/<service_id>")
    def patch_blocked_service(service_id: str):
        enabled = payload.json_body().flag("enabled", required=True)
        return responses.notice(BlockedServices(context.conn()).set_enabled(service_id, enabled))

    @bp.post("/blocked-services/update")
    def post_blocked_services_update():
        payload.json_body()
        return responses.notice(BlockedServices(context.conn()).update_now())
