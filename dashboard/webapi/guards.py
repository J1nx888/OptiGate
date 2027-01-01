"""Checks every API request passes before its view runs.

A request from an admin phone (internal #247, the internal design notes)
also needs a session started from that phone. Away from home (the phone's
tunnel connecting from outside the home network) it may only call the
writes webapi.remote_policy lists as remote-OK, each change it makes goes
into Events, and the session's first use there alerts the admin."""
from __future__ import annotations

import hmac

from flask import g, request

from services.remote_admin import RemoteActivity, RemoteRefused, caller, is_away
from webapi import remote_policy
from webapi.context import conn, deps
from webapi.errors import ApiError

SAFE_METHODS = frozenset({"GET", "HEAD"})

# Endpoints reachable without a session (blueprint-qualified names).
PUBLIC_ENDPOINTS = frozenset({"api.auth_login"})
# Remote writes whose Events entry is written by the view itself.
_LOGGED_BY_VIEW = frozenset({"api.auth_login"})

_UPLOAD_TYPES = ("multipart/form-data",)


def install(bp) -> None:
    @bp.before_request
    def _guard():
        if request.method not in SAFE_METHODS | {"POST", "PUT", "PATCH", "DELETE"}:
            # No CORS: an OPTIONS preflight from another origin gets nothing.
            raise ApiError(405, "http.405", "That method isn't allowed here.")
        if request.method not in SAFE_METHODS:
            _require_body_type()
        try:
            phone = caller(conn(), request.remote_addr)
        except RemoteRefused:
            raise ApiError(403, "remote.refused", "The dashboard isn't available from here.") from None
        g.admin_phone = phone
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        session = deps().current_session()
        # A session works only where it was started: at home, or from
        # that one admin phone. A copied cookie, or a 7-day home session,
        # never works from away.
        if session is None or session.admin_peer_id != (phone.id if phone else None):
            raise ApiError(401, "auth.required", "Sign in to continue.")
        g.admin_session = session
        if is_away(phone) and session.away_at is None:
            RemoteActivity(conn(), phone).used_away(session.token_hash)
        if request.method not in SAFE_METHODS:
            _require_csrf(session)
            if is_away(phone) and not remote_policy.allowed_remotely(request.endpoint):
                RemoteActivity(conn(), phone).refused(remote_policy.refused_text(request.endpoint))
                raise ApiError(403, "remote.at_home_only", "This works only from the home network.")
        return None

    @bp.after_request
    def _record_remote_change(response):
        phone = g.get("admin_phone")
        if (is_away(phone) and request.method not in SAFE_METHODS and response.status_code < 400
                and request.endpoint not in _LOGGED_BY_VIEW):
            RemoteActivity(conn(), phone).changed(_change_text(response))
        return response

    @bp.after_request
    def _no_store(response):
        response.headers["Cache-Control"] = "no-store"
        return response


def _change_text(response) -> str:
    """The action's own notice ("Paused the internet for 3 devices."),
    or its method and path when it has none."""
    body = response.get_json(silent=True) if response.is_json else None
    notice = body.get("notice") if isinstance(body, dict) else None
    text = notice.get("text") if isinstance(notice, dict) else None
    if isinstance(text, str) and text.strip():
        return text.strip()
    return f"{request.method} {request.path}"


def _require_body_type() -> None:
    """A cross-site HTML form can only send urlencoded/multipart/plain text;
    requiring JSON means such a form can never reach a JSON endpoint. The
    upload endpoints (the CA pair, a backup's preview and restore, the
    device CSV, the phone app) accept multipart and rely on the CSRF
    header, which a cross-site form can't set either."""
    if request.content_length in (None, 0) and request.method == "DELETE":
        return  # a bodyless DELETE is fine
    mimetype = request.mimetype or ""
    if mimetype == "application/json" or mimetype in _UPLOAD_TYPES:
        return
    raise ApiError(415, "request.json_required", "Send this request as JSON.")


def _require_csrf(session) -> None:
    sent = request.headers.get("X-CSRF-Token", "")
    expected = session["csrf_token"]
    if not sent or not hmac.compare_digest(sent.encode(), expected.encode()):
        raise ApiError(403, "auth.csrf", "This request is missing its security token. Reload the page and try again.")
