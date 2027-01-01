"""A stand-in for Twitch's servers in the folder's tests: patched over
helix._OPENER.open, it answers from a queue of recorded answers, or by
endpoint, and keeps the requests it saw."""
from __future__ import annotations

import io
import json
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from og_integrations.twitch import helix

CLIENT_ID = "testclientid0000000000000000aa"
SECRET = "testsecret00000000000000000bb"
TOKEN = "testtoken000000000000000000cc"
TOKEN_ANSWER = {"access_token": TOKEN, "expires_in": 5_011_271, "token_type": "bearer"}


def _headers(values):
    headers = Message()
    for key, value in (values or {}).items():
        headers[key] = value
    return headers


class _Response(io.BytesIO):
    def __init__(self, body, headers):
        super().__init__(body)
        self.status = 200
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeTwitch:
    """Queued answers come first; otherwise a token request gets a token
    and a Helix request goes to the function routed for its endpoint,
    called with its query as {name: [values]}."""

    def __init__(self):
        self.seen = []
        self.answers = []
        self.routes = {}

    def answer(self, status, body, headers=None):
        self.answers.append((status, body, headers))

    def route(self, endpoint, handler):
        self.routes[endpoint] = handler

    def calls(self, endpoint):
        """The queries of the requests seen for one Helix endpoint."""
        return [parse_qs(urlsplit(r.full_url).query) for r in self.seen
                if r.full_url.startswith(helix.API_BASE + endpoint + "?") or r.full_url == helix.API_BASE + endpoint]

    def open(self, request, timeout=None):
        self.seen.append(request)
        if self.answers:
            answer = self.answers.pop(0)
        elif request.full_url == helix.TOKEN_URL:
            answer = (200, TOKEN_ANSWER, None)
        else:
            parts = urlsplit(request.full_url)
            endpoint = parts.path.removeprefix(urlsplit(helix.API_BASE).path)
            answer = self.routes[endpoint](parse_qs(parts.query))
            if not isinstance(answer, tuple):
                answer = (200, answer, None)
        if isinstance(answer, Exception):
            raise answer
        status, body, headers = answer
        data = json.dumps(body).encode()
        if status != 200:
            raise HTTPError(request.full_url, status, "err", _headers(headers), io.BytesIO(data))
        return _Response(data, _headers(headers))
