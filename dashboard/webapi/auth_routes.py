"""POST /auth/login, GET /auth/session, POST /auth/logout
(spa/steps/04-auth-sessions.md)."""
from __future__ import annotations

import logging

from flask import g, jsonify, request

import admin_sessions
import auth
import db
from services.result import Notice
from webapi import context, payload
from webapi.errors import ApiError

log = logging.getLogger("dashboard.api")


def _session_json(conn, session: admin_sessions.Session) -> dict:
    return {
        "username": db.get_setting(conn, "admin_username", "") or "",
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at,
        "idle_timeout_seconds": int(admin_sessions.IDLE_TIMEOUT.total_seconds()),
    }


def register(bp) -> None:
    @bp.post("/auth/login", endpoint="auth_login")
    def login():
        body = payload.json_body()
        username = body.text("username", max_len=200)
        password = body.text("password", strip=False, max_len=1024)
        client_ip = request.remote_addr or "unknown"
        deps = context.deps()
        if deps.login_limiter.is_limited(client_ip):
            log.warning("rate-limited dashboard admin login attempt from %s", client_ip)
            raise ApiError(
                429, "auth.rate_limited", "Too many failed login attempts. Wait a minute and try again.",
                headers={"Retry-After": "60"},
            )
        conn = context.conn()
        ok = auth.verify_admin_credentials(
            username, password,
            db.get_setting(conn, "admin_username"), db.get_setting(conn, "admin_password_hash"),
        )
        if not ok:
            deps.login_limiter.record_failure(client_ip)
            log.warning("failed admin login attempt from %s (username: %r)", client_ip, username)
            deps.log_failed_login(client_ip, username)
            raise ApiError(401, "auth.invalid_credentials", "That username or password isn't right.")
        deps.login_limiter.clear(client_ip)
        # Rotate: whatever session this browser had is replaced.
        admin_sessions.revoke(conn, request.cookies.get(admin_sessions.COOKIE_NAME))
        token, session = admin_sessions.create(
            conn, client_ip=client_ip, user_agent=request.user_agent.string,
        )
        response = jsonify(_session_json(conn, session))
        admin_sessions.set_cookie(response, token, secure=request.is_secure)
        return response

    @bp.get("/auth/session")
    def current_session():
        return jsonify(_session_json(context.conn(), g.admin_session))

    @bp.post("/auth/logout")
    def logout():
        admin_sessions.revoke(context.conn(), request.cookies.get(admin_sessions.COOKIE_NAME))
        response = jsonify({"notice": Notice("auth.logout.done", "Signed out.").to_json()})
        admin_sessions.clear_cookie(response, secure=request.is_secure)
        return response
