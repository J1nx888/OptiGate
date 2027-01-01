"""Twitch's Helix API client (internal #152 step B2; design "Credentials and the
app access token" and "Polling").

Every request goes through HelixClient.get(), which:
  - refuses without a Client ID and secret (NotConfigured), and while
    Twitch's last answer said its per-minute bucket is empty
    (RateLimited), without touching the network;
  - obtains an app access token by the client-credentials grant, keeps it
    encrypted in the settings table (never in a backup) and renews it
    before it expires, or once when Twitch refuses it (401);
  - sends the secret only in a POST body and the token only in a header,
    never in a URL, and puts neither in a log line, an error message or
    the call log;
  - reads Twitch's Ratelimit-* headers rather than assuming a number;
  - writes one tw_api_calls row per request (endpoint, purpose, who for
    searches, outcome).

Twitch has no daily quota: a row's quota_day is the UTC date, for the
usage summary only.

Callers fail closed on any HelixError.
"""
from __future__ import annotations

import http.client
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import db
import stored_secrets
from credential_check import CredentialCheck
from curated_tables import ApiCallLog
from http_errors import error_body

from og_integrations.twitch import config

log = logging.getLogger("twitch.helix")

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
REVOKE_URL = "https://id.twitch.tv/oauth2/revoke"
API_BASE = "https://api.twitch.tv/helix/"
# The Helix endpoints OptiGate uses; each costs one point of the bucket.
ENDPOINTS = frozenset({
    "streams", "channels", "users", "games", "search/channels", "search/categories",
    "content_classification_labels", "videos",
})
TOKEN_METHOD = "oauth2/token"
REVOKE_METHOD = "oauth2/revoke"
PURPOSES = frozenset({"setup", "poll", "refresh", "approval", "search"})
CALLS = ApiCallLog("tw_api_calls")
DEFAULT_TIMEOUT = 5.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ERROR_BYTES = 4000
USER_AGENT = "OptiGate"
# A token is renewed this long before Twitch's stated expiry.
RENEW_MARGIN_SECONDS = 300
# When a 429 carries no Ratelimit-Reset: Twitch's bucket refills per minute.
DEFAULT_WAIT_SECONDS = 60

NOT_CONFIGURED_MESSAGE = "Twitch is not set up: paste the Client ID and secret on the Twitch page."
BAD_CREDENTIALS_MESSAGE = (
    "Twitch refused the Client ID or secret. Check the Client ID, or paste a new secret, on the Twitch page."
)
TOKEN_REFUSED_MESSAGE = "Twitch refused a new access token straight after issuing it. Try again in a few minutes."
RATE_LIMITED_MESSAGE = "Twitch's rate limit is reached; OptiGate asks again after {at}."


class HelixError(RuntimeError):
    """A Twitch request couldn't be completed. Callers must fail closed."""


class NotConfigured(HelixError):
    """No Client ID or secret is set (the Twitch admin page)."""


class BadCredentials(HelixError):
    """Twitch refused the Client ID or secret when asked for a token."""


class RateLimited(HelixError):
    """Twitch's per-minute bucket is empty; nothing is sent until reset_at."""

    def __init__(self, reset_at: int) -> None:
        at = datetime.fromtimestamp(reset_at, timezone.utc).strftime("%H:%M:%S UTC")
        super().__init__(RATE_LIMITED_MESSAGE.format(at=at))
        self.reset_at = reset_at


class ApiHttpError(HelixError):
    def __init__(self, status: int, message: str | None = None) -> None:
        super().__init__(message or f"Twitch answered HTTP {status}")
        self.status = status


# A full bucket says nothing about the Client ID and secret.
CREDENTIALS_CHECK = CredentialCheck(
    config.CREDENTIALS_CHECK_SETTING,
    counts=lambda exc: isinstance(exc, HelixError) and not isinstance(exc, RateLimited),
)


@dataclass(frozen=True)
class RateLimit:
    """Twitch's per-minute bucket as its last answer reported it."""
    limit: int
    remaining: int
    reset: int  # epoch seconds

    @classmethod
    def from_headers(cls, headers: Mapping[str, str] | None) -> RateLimit | None:
        if headers is None:
            return None
        try:
            return cls(int(headers["Ratelimit-Limit"]), int(headers["Ratelimit-Remaining"]),
                       int(headers["Ratelimit-Reset"]))
        except (KeyError, TypeError, ValueError):
            return None

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> RateLimit | None:
        try:
            data = json.loads(db.get_setting(conn, config.RATE_LIMIT_SETTING) or "")
            return cls(int(data["limit"]), int(data["remaining"]), int(data["reset"]))
        except (ValueError, TypeError, KeyError):
            return None

    def save(self, conn: sqlite3.Connection) -> None:
        db.set_setting(conn, config.RATE_LIMIT_SETTING,
                       json.dumps({"limit": self.limit, "remaining": self.remaining, "reset": self.reset}))

    def empty_at(self, now: float) -> bool:
        return self.remaining <= 0 and now < self.reset


@dataclass(frozen=True)
class AppToken:
    """An app access token and the Client ID it was issued to."""
    client_id: str
    token: str
    expires_at: int  # epoch seconds

    def usable(self, client_id: str, now: float) -> bool:
        return self.client_id == client_id and now < self.expires_at - RENEW_MARGIN_SECONDS


@dataclass(frozen=True)
class _Answer:
    status: int
    headers: Mapping[str, str] | None
    body: bytes


class _NoRedirect(HTTPRedirectHandler):
    """A redirect is an error: it must never carry the token or the secret
    to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (urllib's signature)
        return None


# Bypass environment proxy variables, like yt_api.py: the proxy helper must
# never call back through the Squid instance waiting for its verdict.
_OPENER = build_opener(ProxyHandler({}), _NoRedirect())


class HelixClient:
    """Twitch's API for one database connection. The connection's caller
    owns the transaction, as with yt_api.call()."""

    def __init__(self, conn: sqlite3.Connection, *, now: Callable[[], float] = time.time,
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        self.conn = conn
        self.now = now
        self.timeout = timeout

    # ---- the credentials and the token ----

    def credentials(self) -> tuple[str, str]:
        client_id = (db.get_setting(self.conn, config.CLIENT_ID_SETTING) or "").strip()
        secret = stored_secrets.get_secret(self.conn, config.CLIENT_SECRET_SETTING).strip()
        if not client_id or not secret:
            raise NotConfigured(NOT_CONFIGURED_MESSAGE)
        return client_id, secret

    def is_configured(self) -> bool:
        try:
            self.credentials()
        except NotConfigured:
            return False
        return True

    def _stored_token(self) -> AppToken | None:
        try:
            data = json.loads(stored_secrets.get_secret(self.conn, config.APP_TOKEN_SETTING) or "")
            return AppToken(str(data["client_id"]), str(data["token"]), int(data["expires_at"]))
        except (ValueError, TypeError, KeyError):
            return None

    def _store_token(self, token: AppToken) -> None:
        value = json.dumps({"client_id": token.client_id, "token": token.token, "expires_at": token.expires_at})
        try:
            stored_secrets.set_secret(self.conn, config.APP_TOKEN_SETTING, value)
        except stored_secrets.StoredSecretError as exc:
            # Never stored in plain text: the next process asks for its own.
            log.warning("could not store the app access token encrypted (%s); it is not kept", type(exc).__name__)

    def _drop_stored_token(self) -> None:
        self.conn.execute("DELETE FROM settings WHERE key = ?", (config.APP_TOKEN_SETTING,))

    def token(self, *, purpose: str, user_id: int | None = None, device_id: int | None = None) -> AppToken:
        """The stored token while it is good for the current Client ID,
        otherwise a new one from Twitch."""
        client_id, secret = self.credentials()
        stored = self._stored_token()
        if stored is not None and stored.usable(client_id, self.now()):
            return stored
        with CREDENTIALS_CHECK.request(self.conn, client_id, secret):
            return self._new_token(client_id, secret, purpose, user_id, device_id)

    def _new_token(self, client_id: str, secret: str, purpose: str,
                   user_id: int | None, device_id: int | None) -> AppToken:
        body = urlencode({"client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"})
        request = Request(TOKEN_URL, data=body.encode(), method="POST", headers={
            "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": USER_AGENT})
        answer = self._send(request, TOKEN_METHOD, purpose, user_id, device_id)
        if answer.status in (400, 401, 403):
            # Twitch: 400 "invalid client secret", 403 "invalid client".
            self._record(TOKEN_METHOD, 0, purpose, "bad_credentials", user_id, device_id,
                         self._message(answer.body, (secret, client_id)))
            raise BadCredentials(BAD_CREDENTIALS_MESSAGE)
        if answer.status != 200:
            self._record(TOKEN_METHOD, 0, purpose, f"http_{answer.status}", user_id, device_id,
                         self._message(answer.body, (secret, client_id)))
            raise ApiHttpError(answer.status)
        data = self._decode(answer.body)
        token, expires_in = data.get("access_token"), data.get("expires_in")
        if not isinstance(token, str) or not token or not isinstance(expires_in, int) or expires_in <= 0:
            self._record(TOKEN_METHOD, 0, purpose, "bad_answer", user_id, device_id, None)
            raise HelixError("Twitch sent an unexpected answer to the token request")
        self._record(TOKEN_METHOD, 0, purpose, "ok", user_id, device_id, None)
        issued = AppToken(client_id, token, int(self.now()) + expires_in)
        self._store_token(issued)
        log.info("obtained a new Twitch app access token (expires in %d s)", expires_in)
        return issued

    def forget_token(self, *, revoke: bool = True) -> None:
        """Drops the stored token, and asks Twitch to revoke it (for
        "Remove" and a replaced secret). A failed revoke is logged and
        ignored: the token covers public data only and expires anyway."""
        stored = self._stored_token()
        self._drop_stored_token()
        if not revoke or stored is None:
            return
        body = urlencode({"client_id": stored.client_id, "token": stored.token})
        request = Request(REVOKE_URL, data=body.encode(), method="POST", headers={
            "Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT})
        try:
            answer = self._send(request, REVOKE_METHOD, "setup", None, None)
        except HelixError:
            return
        self._record(REVOKE_METHOD, 0, "setup", "ok" if answer.status == 200 else f"http_{answer.status}",
                     None, None, None)

    # ---- one request ----

    def rate_limit(self) -> RateLimit | None:
        return RateLimit.load(self.conn)

    def get(self, endpoint: str, params: Mapping[str, Any] | list[tuple[str, Any]], *, purpose: str,
            user_id: int | None = None, device_id: int | None = None) -> dict[str, Any]:
        """One Helix request: GET {API_BASE}{endpoint}?{params}. A list of
        pairs repeats a parameter (user_id=1&user_id=2)."""
        if endpoint not in ENDPOINTS:
            raise ValueError(f"unknown Twitch endpoint {endpoint!r}")
        if purpose not in PURPOSES:
            raise ValueError(f"unknown Twitch API purpose {purpose!r}")
        client_id, secret = self.credentials()
        bucket = self.rate_limit()
        if bucket is not None and bucket.empty_at(self.now()):
            raise RateLimited(bucket.reset)

        url = API_BASE + endpoint + ("?" + urlencode(params, doseq=True) if params else "")
        token = self.token(purpose=purpose, user_id=user_id, device_id=device_id)
        with CREDENTIALS_CHECK.request(self.conn, client_id, secret):
            return self._ask(endpoint, url, token, client_id, secret, purpose, user_id, device_id)

    def _ask(self, endpoint: str, url: str, token: AppToken, client_id: str, secret: str, purpose: str,
             user_id: int | None, device_id: int | None) -> dict[str, Any]:
        """The endpoint's answer, with one new token if Twitch refuses the
        given one."""
        for attempt in (1, 2):
            request = Request(url, headers={
                "Accept": "application/json", "User-Agent": USER_AGENT,
                "Client-Id": client_id, "Authorization": f"Bearer {token.token}"})
            answer = self._send(request, endpoint, purpose, user_id, device_id)
            hidden = (token.token, client_id, secret)
            bucket = RateLimit.from_headers(answer.headers)
            if bucket is not None:
                bucket.save(self.conn)
            if answer.status == 200:
                self._record(endpoint, 1, purpose, "ok", user_id, device_id, None)
                return self._decode(answer.body)
            if answer.status == 401:
                self._record(endpoint, 1, purpose, "http_401", user_id, device_id, self._message(answer.body, hidden))
                self._drop_stored_token()
                if attempt == 2:
                    raise ApiHttpError(401, TOKEN_REFUSED_MESSAGE)
                log.info("Twitch refused the app access token; asking for a new one")
                token = self._new_token(client_id, secret, purpose, user_id, device_id)
                continue
            if answer.status == 429:
                reset = bucket.reset if bucket is not None else int(self.now()) + DEFAULT_WAIT_SECONDS
                RateLimit(bucket.limit if bucket else 0, 0, reset).save(self.conn)
                self._record(endpoint, 1, purpose, "rate_limited", user_id, device_id, None)
                raise RateLimited(reset)
            self._record(endpoint, 1, purpose, f"http_{answer.status}", user_id, device_id,
                         self._message(answer.body, hidden))
            raise ApiHttpError(answer.status)
        raise AssertionError("unreachable")

    def _send(self, request: Request, method: str, purpose: str, user_id: int | None,
              device_id: int | None) -> _Answer:
        """The answer, an HTTP error status included. Only a failure to
        reach Twitch raises, with nothing of the request in the message."""
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                return _Answer(response.status, response.headers, response.read(MAX_RESPONSE_BYTES))
        except HTTPError as exc:
            return _Answer(exc.code, exc.headers, error_body(exc, MAX_ERROR_BYTES))
        except (URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            self._record(method, 0, purpose, "network_error", user_id, device_id, type(exc).__name__)
            raise HelixError(f"could not reach Twitch ({type(exc).__name__})") from None

    def _record(self, method: str, units: int, purpose: str, outcome: str,
                user_id: int | None, device_id: int | None, detail: str | None) -> None:
        day = datetime.fromtimestamp(self.now(), timezone.utc).date().isoformat()
        CALLS.record(self.conn, day, method, units, purpose, outcome, user_id, device_id, detail)

    @staticmethod
    def _message(body: bytes, hidden: tuple[str, ...]) -> str | None:
        """Twitch's own error text for the call log, with anything secret
        taken out in case an answer ever echoes it."""
        try:
            message = json.loads(body).get("message")
        except (ValueError, AttributeError):
            return None
        if not isinstance(message, str):
            return None
        for value in hidden:
            if value:
                message = message.replace(value, "***")
        return message

    @staticmethod
    def _decode(body: bytes) -> dict[str, Any]:
        try:
            decoded = json.loads(body)
        except ValueError:
            raise HelixError("Twitch sent malformed JSON") from None
        if not isinstance(decoded, dict):
            raise HelixError("Twitch sent an unexpected answer")
        return decoded
