#!/usr/bin/env python3
"""Client for Technitium DNS Server's HTTP API (docs/server/technitium.md).

OptiGate talks only to the loopback API (127.0.0.1:TECHNITIUM_API_PORT),
authenticated with the static token Technitium's entrypoint writes to
/auth/api-token (the optigate_technitium_auth volume, mounted read-only
here). The token is read from that file on first use, and once more after
an "invalid-token" reply, so a rotated token is picked up without a
restart. A missing or damaged file fails closed: no request is sent.

Every call is a form-encoded POST. Technitium answers errors with HTTP 200
too, so the reply's JSON `status` decides: "ok" is success; anything else
("error", "invalid-token") raises TechnitiumError, as does any transport
failure.

Stdlib only: common/ is also copied into the proxy image (Python 3.11).
"""
from __future__ import annotations

import http.client
import json
import re
import threading
import urllib.parse
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from dns_layout import DEFAULT_API_TOKEN_FILE

DEFAULT_TIMEOUT = 5.0
# settings/get and a stats reply are a few KB. More
# than this means something is wrong, and a cut-off body must never reach
# the JSON parser.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
# TechnitiumError.status when the token file is missing or damaged.
MISSING_TOKEN = "missing-token"

_TOKEN_LENGTH = 64
_TOKEN = re.compile(rf"[0-9a-f]{{{_TOKEN_LENGTH}}}")

_STATS_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

# Never through a proxy from the environment: the API is on this box's loopback.
_OPENER = build_opener(ProxyHandler({}))


def read_token(path: str) -> str | None:
    """The token in the file at `path`, or None when the file is missing,
    unreadable or doesn't hold 64 lowercase hex characters."""
    try:
        with open(path, encoding="ascii") as f:
            # One more than a token: the line ending, or what makes a longer file fail the match.
            token = f.read(_TOKEN_LENGTH + 1).strip()
    except (OSError, ValueError):
        return None
    return token if _TOKEN.fullmatch(token) else None


class TechnitiumError(RuntimeError):
    """Any failure talking to Technitium: no usable token, unreachable, a
    non-2xx reply, a malformed body, or a JSON status other than "ok".
    `status` is that JSON status ("error", "invalid-token", ...),
    MISSING_TOKEN when the token file is missing or damaged, or None when
    there was no reply."""

    def __init__(self, message: str, status: str | None = None) -> None:
        super().__init__(message)
        self.status = status


class TechnitiumClient:
    """Technitium's API at one base URL, with the token from one file. The
    token travels only in the Authorization header, so it never appears in
    a URL or an error message. Safe to share between threads."""

    def __init__(self, base_url: str, token_file: str = DEFAULT_API_TOKEN_FILE,
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError(f"Technitium's API URL must start with http:// or https://, got {base_url!r}")
        if timeout <= 0:
            raise ValueError(f"timeout must be positive, got {timeout}")
        self._base_url = base_url.rstrip("/")
        self._token_file = token_file
        self._timeout = timeout
        self._token = ""
        self._token_lock = threading.Lock()

    def health_check(self) -> dict:
        """/api/dnsClient/healthCheck: Technitium resolves `localhost` through
        itself. Needs no token from loopback."""
        return self._call("/api/dnsClient/healthCheck", authenticated=False)

    def get_settings(self) -> dict:
        return self._response("/api/settings/get")

    def set_settings(self, params: dict[str, str]) -> dict:
        """Changes only the settings named in `params`; returns every setting after the change."""
        return self._response("/api/settings/set", params)

    def get_stats_between(self, start: datetime, end: datetime) -> dict:
        """The dashboard statistics from `start` to `end` (UTC): per minute for
        a short span, per hour or day for longer ones."""
        params = {
            "type": "Custom",
            "start": start.strftime(_STATS_TIME_FORMAT),
            "end": end.strftime(_STATS_TIME_FORMAT),
            "utc": "true",
        }
        return self._response("/api/dashboard/stats/get", params)

    def flush_cache(self) -> None:
        self._response("/api/cache/flush")

    def delete_cached(self, domain: str) -> None:
        """Deletes `domain`'s zone from Technitium's cache."""
        self._response("/api/cache/delete", {"domain": domain})

    def _response(self, path: str, params: dict[str, str] | None = None) -> dict:
        """The `response` object every authenticated endpoint wraps its data in."""
        response = self._call(path, params).get("response")
        if not isinstance(response, dict):
            raise TechnitiumError(f"{path}: the reply has no response object")
        return response

    def _call(self, path: str, params: dict[str, str] | None = None, *, authenticated: bool = True) -> dict:
        if not authenticated:
            return self._send(path, params, None)
        token = self._token or self._read_token(path)
        try:
            return self._send(path, params, token)
        except TechnitiumError as exc:
            # Technitium was restarted with a new token (rotation): read the
            # file again and retry once, only if it now holds another token.
            if exc.status != "invalid-token" or self._read_token(path) == token:
                raise
            return self._send(path, params, self._token)

    def _read_token(self, path: str) -> str:
        """The token in the file, remembered for later calls. Raises with
        status MISSING_TOKEN, before any request, when it is missing,
        unreadable or not 64 lowercase hex characters."""
        with self._token_lock:
            token = read_token(self._token_file)
            if token is None:
                self._token = ""
                raise TechnitiumError(
                    f"{path}: Technitium's API token is missing or unreadable ({self._token_file})", MISSING_TOKEN
                )
            self._token = token
            return token

    def _send(self, path: str, params: dict[str, str] | None, token: str | None) -> dict:
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"

        data = urllib.parse.urlencode(params or {}).encode("ascii")
        body = self._post(self._base_url + path, data, headers)

        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise TechnitiumError(f"{path}: malformed JSON in the reply") from exc
        if not isinstance(payload, dict):
            raise TechnitiumError(f"{path}: the reply is not a JSON object")

        status = payload.get("status")
        if status != "ok":
            detail = payload.get("errorMessage") or "no error message"
            raise TechnitiumError(f"{path}: {status}: {detail}", status if isinstance(status, str) else None)
        return payload

    def _post(self, url: str, data: bytes, headers: dict[str, str]) -> bytes:
        request = Request(url, data=data, headers=headers, method="POST")
        try:
            with _OPENER.open(request, timeout=self._timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES)
                if len(body) == MAX_RESPONSE_BYTES and response.read(1):
                    raise TechnitiumError(f"the reply from {url} exceeded the {MAX_RESPONSE_BYTES}-byte cap")
                return body
        except HTTPError as exc:
            raise TechnitiumError(f"HTTP {exc.code} from {url}") from exc
        except URLError as exc:
            raise TechnitiumError(f"could not reach {url}: {exc.reason}") from exc
        except TimeoutError as exc:
            raise TechnitiumError(f"request to {url} timed out") from exc
        except (OSError, http.client.HTTPException) as exc:  # e.g. a reset mid-read (internal #101)
            raise TechnitiumError(f"reading {url} failed: {exc}") from exc
