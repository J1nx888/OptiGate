"""Health page API (the internal planning notes)."""
from __future__ import annotations

from flask import jsonify, request

from services import health as health_service
from webapi import context, payload, reauth, responses


def register(bp) -> None:
    @bp.get("/health")
    def get_health():
        # The sni-router stats link uses the host the browser reached us on.
        # ?page= asks for one Health page's cards only (internal #463).
        page = request.args.get("page")

        if page is None:
            return jsonify(health_service.health_view(context.conn(), browser_host=request.host))

        return jsonify(health_service.HealthPage(context.conn(), page, browser_host=request.host).to_json())

    @bp.post("/health/dns-pinning")
    def post_dns_pinning():
        body = payload.json_body()
        mode = body.text("mode", required=True, max_len=20)
        return responses.notice(health_service.set_dns_pinning_mode(context.conn(), mode))

    @bp.post("/health/nic-live")
    def post_nic_live():
        """{"on": true | false}: live network-card loss monitoring (internal #148)."""
        body = payload.json_body()
        return responses.notice(health_service.set_nic_live(context.conn(), body.flag("on", required=True)))

    @bp.post("/health/nic-baseline")
    def post_nic_baseline():
        payload.json_body()
        return responses.notice(health_service.reset_nic_baseline(context.conn()))

    @bp.post("/health/interception/off")
    def post_interception_off():
        """{"duration": "15m" | "1h" | "until_on", "admin_password"} (internal #142):
        a signed-in session alone must not be enough to turn filtering off
        for the whole house."""
        body = payload.json_body()
        # Checked first, so a bad request never spends a password attempt.
        duration = health_service.interception_off_duration(body.text("duration", required=True, max_len=20))
        reauth.confirm_admin_password(body.text("admin_password", strip=False, max_len=1000),
                                      error_code="health.interception.wrong_password",
                                      record_refusal=health_service.record_interception_off_refusal)
        return responses.notice(health_service.turn_interception_off(
            context.conn(), duration, client_ip=request.remote_addr or "unknown"))

    @bp.post("/health/interception/on")
    def post_interception_on():
        """Turning filtering back on is the safe direction: no password."""
        payload.json_body()
        return responses.notice(health_service.turn_interception_on(
            context.conn(), client_ip=request.remote_addr or "unknown"))
