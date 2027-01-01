"""Test stand-ins for Technitium's HTTP API at the urllib layer
(technitium_client._OPENER.open), so tests run the real TechnitiumClient,
token handling included, and for the token file Technitium's entrypoint
writes. A helper module, not a test module."""
from __future__ import annotations

import json
import os
import urllib.parse
from urllib.error import URLError

import technitium_client

TOKEN = "0123456789abcdef" * 4

# A stats/get response, trimmed to what the dashboard reads.
STATS = {
    "stats": {
        "totalQueries": 1200, "totalNoError": 1000, "totalServerFailure": 3, "totalNxDomain": 40,
        "totalRefused": 0, "totalAuthoritative": 10, "totalRecursive": 500, "totalCached": 650,
        "totalBlocked": 90, "totalDropped": 0, "totalClients": 3, "cachedEntries": 4321,
    },
    "mainChartData": {
        "labelFormat": "MM/dd HH",
        "labels": ["2026-10-07T10:00:00.0000000Z", "2026-10-07T11:00:00.0000000Z"],
        "datasets": [
            {"label": "Total", "data": [700, 500]},
            {"label": "Blocked", "data": [60, 30]},
            {"label": "Cached", "data": [400, 250]},
        ],
    },
    "topDomains": [{"name": "www.example.org", "hits": 120}, {"name": "cdn.example.net", "hits": 80}],
    "topBlockedDomains": [{"name": "ads.example.com", "hits": 50}],
}


def use_token(monkeypatch, directory) -> str:
    """Writes TOKEN to an api-token file in `directory` and points the
    dashboard at it (TECHNITIUM_API_TOKEN_FILE); returns the file's path."""
    path = os.path.join(str(directory), "api-token")
    with open(path, "w", encoding="ascii") as file:
        file.write(TOKEN)
    monkeypatch.setenv("TECHNITIUM_API_TOKEN_FILE", path)
    return path


class FakeResponse:
    """Stands in for what opener.open() returns; reads continue where the last one stopped."""

    def __init__(self, body: bytes) -> None:
        self._body = body
        self._pos = 0

    def read(self, n: int = -1) -> bytes:
        end = len(self._body) if n is None or n < 0 else self._pos + n
        chunk = self._body[self._pos:end]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeTechnitiumApi:
    """Answers the API paths the dashboard and controller call, from canned
    replies, and records each request (base URL, path, form, Authorization
    header, timeout). With down=True every request fails like a refused
    connection."""

    def __init__(self, stats: dict | None = None, down: bool = False) -> None:
        self.stats = STATS if stats is None else stats
        self.down = down
        self.requests: list[dict] = []

    def install(self, monkeypatch) -> FakeTechnitiumApi:
        monkeypatch.setattr(technitium_client._OPENER, "open", self._open)
        return self

    def paths(self) -> list[str]:
        return [request["path"] for request in self.requests]

    def _open(self, request, timeout=None) -> FakeResponse:
        url = urllib.parse.urlsplit(request.full_url)
        self.requests.append({
            "url": f"{url.scheme}://{url.netloc}",
            "path": url.path,
            "form": dict(urllib.parse.parse_qsl((request.data or b"").decode("ascii"))),
            "auth": request.get_header("Authorization"),
            "timeout": timeout,
        })
        if self.down:
            raise URLError("connection refused")
        if url.path == "/api/dnsClient/healthCheck":
            return self._reply({"server": "optigate-dns", "status": "ok"})
        if url.path == "/api/dashboard/stats/get":
            return self._reply({"response": self.stats, "server": "optigate-dns", "status": "ok"})
        if url.path == "/api/cache/flush":
            return self._reply({"response": {}, "server": "optigate-dns", "status": "ok"})
        return self._reply({"status": "error", "errorMessage": f"no fake for {url.path}"})

    @staticmethod
    def _reply(payload: dict) -> FakeResponse:
        return FakeResponse(json.dumps(payload).encode("utf-8"))
