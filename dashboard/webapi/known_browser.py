"""A browser the admin has signed in on before. It has its own limit on
wrong admin passwords instead of the account's (internal #463, #823), so a device
on the home network sending wrong passwords for the account can't keep the
admin out (OWASP's "device cookie").

The cookie is a random value and its HMAC keyed with the admin password's
hash: nothing is stored, and changing the password forgets every browser.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

import db

COOKIE_NAME = "og_known_browser"
LIFETIME = timedelta(days=365)
# Every check that asks for the admin password is under the API.
_PATH = "/api/v1"
_PURPOSE = b"optigate-known-browser:"
_NONCE_BYTES = 32
_SEPARATOR = "."


class KnownBrowser:
    def __init__(self, conn) -> None:
        self._conn = conn

    def _mac(self, nonce: str) -> str | None:
        password_hash = db.get_setting(self._conn, "admin_password_hash")
        if not password_hash:
            return None
        return hmac.new(_PURPOSE + password_hash.encode(), nonce.encode(), hashlib.sha256).hexdigest()

    def identify(self, cookie: str | None) -> str | None:
        """The browser this cookie was made for, None when it isn't one of ours."""
        nonce, _, mac = (cookie or "").partition(_SEPARATOR)
        expected = self._mac(nonce) if nonce else None
        if expected is None or not hmac.compare_digest(expected.encode(), mac.encode()):
            return None
        return nonce

    def remember(self, response, *, secure: bool) -> None:
        nonce = secrets.token_urlsafe(_NONCE_BYTES)
        mac = self._mac(nonce)
        if mac is None:
            return
        response.set_cookie(
            COOKIE_NAME, f"{nonce}{_SEPARATOR}{mac}", max_age=int(LIFETIME.total_seconds()),
            path=_PATH, secure=secure, httponly=True, samesite="Strict",
        )
