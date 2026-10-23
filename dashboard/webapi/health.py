"""Health page API (the internal planning notes)."""
from __future__ import annotations

from flask import jsonify, request

from services import health as health_service
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/health")
    def get_health():
        # The sni-router stats link uses the host the browser reached us on.
        return jsonify(health_service.health_view(context.conn(), browser_host=request.host))

    @bp.post("/health/dns-pinning")
    def post_dns_pinning():
        body = payload.json_body()
        mode = body.text("mode", required=True, max_len=20)
        return responses.notice(health_service.set_dns_pinning_mode(context.conn(), mode))

    @bp.post("/health/nic-baseline")
    def post_nic_baseline():
        payload.json_body()
        return responses.notice(health_service.reset_nic_baseline(context.conn()))
