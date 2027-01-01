"""POST /auth/login, GET /auth/session, POST /auth/logout
(the internal planning notes)."""
from __future__ import annotations

import logging

from flask import g, jsonify, request

import admin_sessions
import auth
import db
from services.remote_admin import RemoteActivity, is_away
from services.result import Notice
from services.sign_in_alert import AccountLockAlert
from webapi import context, payload
from webapi.known_browser import COOKIE_NAME as KNOWN_BROWSER_COOKIE, KnownBrowser
from webapi.errors import ApiError

log = logging.getLogger("dashboard.api")

# A username and password, with room to spare.
SIGN_IN_MAX_BYTES = 16 * 1024


def _session_json(conn, session: admin_sessions.Session) -> dict:
    phone = g.get("admin_phone")
    return {
        "username": db.get_setting(conn, "admin_username", "") or "",
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at,
        "idle_timeout_seconds": int(session.idle_timeout.total_seconds()),
        # An admin phone away from home right now (internal #247): the SPA
        # shows a badge and greys out the at-home-only actions. /meta
        # repeats it every 30 seconds, as the phone comes and goes.
        "remote": is_away(phone),
        "admin_phone": phone.name if phone is not None else None,
    }


def register(bp) -> None:
    @bp.post("/auth/login", endpoint="auth_login")
    def login():
        client_ip = request.remote_addr or "unknown"
        deps = context.deps()
        conn = context.conn()
        known_browser = KnownBrowser(conn)
        browser = known_browser.identify(request.cookies.get(KNOWN_BROWSER_COOKIE))
        deps.sign_in_limits.refuse_if_limited(client_ip, known_browser=browser)

        request.max_content_length = SIGN_IN_MAX_BYTES
        body = payload.json_body()
        username = body.text("username", max_len=200)
        password = body.text("password", strip=False, max_len=1024)
        expected_username = db.get_setting(conn, "admin_username")
        attempt = deps.sign_in_limits.start(
            client_ip, right_username=auth.admin_username_matches(username, expected_username), known_browser=browser,
        )
        ok = auth.verify_admin_credentials(
            username, password, expected_username, db.get_setting(conn, "admin_password_hash"),
        )
        if not ok:
            if attempt.failed():
                AccountLockAlert(conn).send()
            log.warning("failed admin login attempt from %s (username: %r)", client_ip, username)
            deps.log_failed_login(client_ip, username)
            raise ApiError(401, "auth.invalid_credentials", "That username or password isn't right.")

        attempt.succeeded()
        # Rotate: whatever session this browser had is replaced.
        admin_sessions.revoke(conn, request.cookies.get(admin_sessions.COOKIE_NAME))
        phone = g.get("admin_phone")
        peer_id = phone.id if phone is not None else None
        token, session = admin_sessions.create(
            conn, client_ip=client_ip, user_agent=request.user_agent.string, admin_peer_id=peer_id,
        )
        if phone is not None:
            RemoteActivity(conn, phone).signed_in(session.token_hash)
        response = jsonify(_session_json(conn, session))
        admin_sessions.set_cookie(response, token, secure=request.is_secure, admin_peer_id=peer_id)
        known_browser.remember(response, secure=request.is_secure)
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
