"""Updates API (Settings -> General, internal #749, docs/dashboard/api.md)."""
from __future__ import annotations

from flask import jsonify, request

import system_events
from services.updates import Updates
from webapi import context, payload, reauth, responses

EVENT_SOURCE = "updates"
_PASSWORD_MAX_LENGTH = 1024


def _record_refusal(conn, *, client_ip: str) -> None:
    system_events.log_event(conn, EVENT_SOURCE, "error", f"Upgrade or go back refused: wrong admin password from {client_ip}.")
    conn.commit()


def _confirm_admin_password(body) -> None:
    """A signed-in session alone must not be enough to replace the box's software."""
    reauth.confirm_admin_password(body.text("admin_password", strip=False, max_len=_PASSWORD_MAX_LENGTH),
                                  error_code="updates.wrong_password", record_refusal=_record_refusal)


def _record_request(conn, message: str) -> None:
    system_events.log_event(conn, EVENT_SOURCE, "info", f"{message} (asked from {request.remote_addr or 'unknown'}).")
    conn.commit()


def register(bp) -> None:
    @bp.get("/updates")
    def updates_view():
        return jsonify(Updates(context.conn()).view())

    @bp.put("/updates/check")
    def put_updates_check():
        body = payload.json_body()
        return responses.notice(Updates(context.conn()).set_enabled(body.flag("enabled", required=True)))

    @bp.post("/updates/check")
    def post_updates_check():
        payload.json_body()
        return responses.notice(Updates(context.conn()).check_now())

    @bp.post("/updates/upgrade")
    def post_updates_upgrade():
        body = payload.json_body()
        _confirm_admin_password(body)
        conn = context.conn()
        notice = Updates(conn).request_upgrade("admin")
        _record_request(conn, notice.text)
        return responses.notice(notice)

    @bp.post("/updates/go-back")
    def post_updates_go_back():
        body = payload.json_body()
        _confirm_admin_password(body)
        conn = context.conn()
        notice = Updates(conn).request_go_back("admin")
        _record_request(conn, notice.text)
        return responses.notice(notice)
