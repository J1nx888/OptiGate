"""Asking for the admin password again before a sensitive action, when a
signed-in session alone must not be enough: taking a backup off the box
(internal #176), turning interception off (internal #142), changing the admin login or
restoring a backup (internal #463)."""
from __future__ import annotations

from typing import Callable

from flask import request

from services.settings_accounts import AdminLogin
from services.sign_in_alert import AccountLockAlert
from webapi import context
from webapi.known_browser import COOKIE_NAME as KNOWN_BROWSER_COOKIE, KnownBrowser
from webapi.errors import ApiError


def confirm_admin_password(password: str, *, error_code: str, record_refusal: Callable[..., None],
                           field: str = "admin_password") -> None:
    """Raises unless `password` is the admin password. Wrong attempts count
    against the same budgets as the sign-in page, and
    `record_refusal(conn, client_ip=...)` logs each one. 403, not 401: the
    session itself is still valid."""
    client_ip = request.remote_addr or "unknown"
    conn = context.conn()
    attempt = context.deps().sign_in_limits.start(
        client_ip, right_username=True,
        known_browser=KnownBrowser(conn).identify(request.cookies.get(KNOWN_BROWSER_COOKIE)))
    if not AdminLogin(conn).password_matches(password):
        if attempt.failed():
            AccountLockAlert(conn).send()
        record_refusal(conn, client_ip=client_ip)
        raise ApiError(403, error_code, "That isn't the admin password.", field=field)

    attempt.succeeded()
