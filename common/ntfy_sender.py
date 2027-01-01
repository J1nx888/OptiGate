#!/usr/bin/env python3
"""Push alerts to the parents' phones through ntfy (internal #214,
the internal design notes). One message, one retry policy, so any
feature that needs to tell a parent something can reuse it.

The server, topic and access token are settings. The topic and token
are stored secrets (common/stored_secrets.py), and only travel in a
backup's encrypted envelope: anyone holding them can read or post the
household's alerts. Messages carry no person or device name: ntfy's
server sees them, and the dashboard has the details.

Redirects are never followed, so the token is only ever sent to the
configured server.
"""
from __future__ import annotations

import re
import sqlite3
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import db
import stored_secrets

SERVER_SETTING = "ntfy_server"
TOPIC_SETTING = "ntfy_topic"
TOKEN_SETTING = "ntfy_token"
DEFAULT_SERVER = "https://ntfy.sh"

TITLE = "OptiGate"
TIMEOUT_SECONDS = 5.0
ATTEMPTS = 2
RETRY_WAIT_SECONDS = 2.0
_SERVER_ERROR = 500
_TOO_MANY_REQUESTS = 429
# ntfy answers with the message it took, a few hundred bytes.
_MAX_ANSWER_BYTES = 64 * 1024

# ntfy's own topic rule.
_TOPIC = re.compile(r"[A-Za-z0-9_-]{1,64}")


class NtfyError(RuntimeError):
    """The alert wasn't delivered. Callers log it and carry on."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (urllib's signature)
        return None


class NtfySender:
    """Sends one alert to the household's ntfy topic."""

    def __init__(self, server: str, topic: str, token: str, opener=None, sleep=time.sleep) -> None:
        self._server = server.strip().rstrip("/")
        self._topic = topic.strip()
        self._token = token.strip()
        self._opener = opener or build_opener(ProxyHandler({}), _NoRedirect())
        self._sleep = sleep

    @classmethod
    def from_settings(cls, conn: sqlite3.Connection, **kwargs) -> NtfySender:
        return cls(
            db.get_setting(conn, SERVER_SETTING) or DEFAULT_SERVER,
            stored_secrets.get_secret(conn, TOPIC_SETTING),
            stored_secrets.get_secret(conn, TOKEN_SETTING),
            **kwargs,
        )

    def configured(self) -> bool:
        return self.valid_topic(self._topic) and self.valid_server(self._server)

    @staticmethod
    def valid_topic(topic: str) -> bool:
        return bool(_TOPIC.fullmatch(topic))

    @staticmethod
    def valid_server(server: str) -> bool:
        try:
            parts = urlsplit(server)
            _ = parts.port  # ValueError for one that isn't 0 to 65535
        except ValueError:
            return False
        return parts.scheme in ("http", "https") and bool(parts.hostname)

    def send(self, message: str, click: str = "") -> None:
        """Delivers `message`, trying again once after a short wait; tapping
        it opens `click` when given. Raises NtfyError when it isn't
        configured or every attempt failed."""
        if not self.configured():
            raise NtfyError("ntfy alerts aren't set up (server and topic)")

        request = Request(
            f"{self._server}/{quote(self._topic)}",
            data=message.encode("utf-8"),
            headers=self._headers(click),
            method="POST",
        )

        failure = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                self._sleep(RETRY_WAIT_SECONDS)
            try:
                with self._opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                    response.read(_MAX_ANSWER_BYTES)
                return
            except HTTPError as exc:
                failure = f"HTTP {exc.code}"
                if exc.code < _SERVER_ERROR and exc.code != _TOO_MANY_REQUESTS:
                    break  # a wrong topic or token: trying again won't help
            except (URLError, OSError, HTTPException) as exc:
                failure = str(getattr(exc, "reason", exc))

        raise NtfyError(f"ntfy alert not delivered: {failure}")

    def _headers(self, click: str) -> dict[str, str]:
        headers = {"Title": TITLE, "Content-Type": "text/plain; charset=utf-8"}
        if click:
            headers["Click"] = click
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers
