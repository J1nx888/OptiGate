"""Checks every API request passes before its view runs."""
from __future__ import annotations

import hmac

from flask import g, request

from webapi.context import deps
from webapi.errors import ApiError

SAFE_METHODS = frozenset({"GET", "HEAD"})

# Endpoints reachable without a session (blueprint-qualified names).
PUBLIC_ENDPOINTS = frozenset({"api.auth_login"})

_UPLOAD_TYPES = ("multipart/form-data",)


def install(bp) -> None:
    @bp.before_request
    def _guard():
        if request.method not in SAFE_METHODS | {"POST", "PUT", "PATCH", "DELETE"}:
            # No CORS: an OPTIONS preflight from another origin gets nothing.
            raise ApiError(405, "http.405", "That method isn't allowed here.")
        if request.method not in SAFE_METHODS:
            _require_body_type()
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        session = deps().current_session()
        if session is None:
            raise ApiError(401, "auth.required", "Sign in to continue.")
        g.admin_session = session
        if request.method not in SAFE_METHODS:
            _require_csrf(session)
        return None

    @bp.after_request
    def _no_store(response):
        response.headers["Cache-Control"] = "no-store"
        return response


def _require_body_type() -> None:
    """A cross-site HTML form can only send urlencoded/multipart/plain text;
    requiring JSON means such a form can never reach a JSON endpoint. The
    three upload endpoints accept multipart and rely on the CSRF header,
    which a cross-site form can't set either."""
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
