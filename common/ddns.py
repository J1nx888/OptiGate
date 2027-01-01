#!/usr/bin/env python3
"""Keeps the endpoint's name pointing at the home connection (internal #214,
the internal design notes, Decisions: DDNS).

The phones reach the box at `tunnel_endpoint`, a name. When that name is
hosted on deSEC and a deSEC token is stored, the controller asks deSEC's
check service for the home's public IPv4 address and updates the name's A
record when it changes (controller/ddns_sync.py). The AAAA record is
cleared: the tunnel only listens on IPv4, so a phone that tried an IPv6
address would never connect.

The token is a stored secret (common/stored_secrets.py) and travels only
in a backup's encrypted envelope. deSEC lets a token be limited to one
name; the docs ask for that. It is only ever sent to deSEC's update host,
and redirects are never followed.

Stdlib only, like common/tunnel.py.
"""
from __future__ import annotations

import ipaddress
import json
import re
import sqlite3
from dataclasses import asdict, dataclass, replace
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import db
import stored_secrets
import tunnel

TOKEN_SETTING = "ddns_token"
STATUS_SETTING = tunnel.DDNS_STATUS_SETTING

CHECK_URL = "https://checkipv4.dedyn.io/"
UPDATE_URL = "https://update.dedyn.io/"
TIMEOUT_SECONDS = 10.0
_GOOD = "good"
_UNAUTHORIZED = 401
_NOT_FOUND = 404
_TOO_MANY_REQUESTS = 429
_MAX_ANSWER_BYTES = 256

# Addresses a router can't forward a port from: private, carrier NAT,
# loopback and link-local.
_UNREACHABLE = tuple(ipaddress.ip_network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
))

# Printable ASCII without spaces: it goes in a header.
_TOKEN = re.compile(r"[!-~]{16,128}")


class DdnsError(RuntimeError):
    """The address couldn't be checked or the name couldn't be updated."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (urllib's signature)
        return None


class DdnsSettings:
    """Reader: the name to keep up to date and the token, from settings."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def name(self) -> str | None:
        """The name to keep up to date: none while protection away from
        home is off."""
        return self.host_name() if tunnel.enabled(self._conn) else None

    def host_name(self) -> str | None:
        """The endpoint's host when it is a name; None for an IPv4 address
        or no endpoint."""
        endpoint = tunnel.endpoint(self._conn)
        if not endpoint:
            return None

        host = endpoint.rpartition(":")[0]
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return host

        return None

    def token(self) -> str:
        return stored_secrets.get_secret(self._conn, TOKEN_SETTING)

    @staticmethod
    def valid_token(token: str) -> bool:
        return bool(_TOKEN.fullmatch(token))


@dataclass(frozen=True)
class DdnsStatus:
    """Model: what the last check found. Times are db.now_iso() stamps."""

    name: str = ""
    address: str = ""
    updated_at: str = ""
    checked_at: str = ""
    error: str = ""

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> DdnsStatus:
        """A missing or damaged value reads as never checked."""
        try:
            stored = json.loads(db.get_setting(conn, STATUS_SETTING) or "{}")
        except ValueError:
            return cls()

        if not isinstance(stored, dict):
            return cls()

        return cls(**{key: str(stored.get(key) or "") for key in asdict(cls())})

    def save(self, conn: sqlite3.Connection) -> None:
        db.set_setting(conn, STATUS_SETTING, json.dumps(asdict(self), sort_keys=True))

    @staticmethod
    def forget(conn: sqlite3.Connection) -> None:
        """The next cycle checks and updates at once."""
        db.set_setting(conn, STATUS_SETTING, "")

    def checked(self, name: str, at: str, error: str = "") -> DdnsStatus:
        """The last update is kept only while it was for the same name."""
        kept = self if name == self.name else DdnsStatus()
        return replace(kept, name=name, checked_at=at, error=error)

    def updated(self, name: str, address: str, at: str) -> DdnsStatus:
        return DdnsStatus(name=name, address=address, updated_at=at, checked_at=at)


class AddressCheck:
    """deSEC's check service, which needs no account or token."""

    def __init__(self, opener=None) -> None:
        self._opener = opener or build_opener(ProxyHandler({}), _NoRedirect())

    def public_address(self) -> ipaddress.IPv4Address:
        """The home connection's public IPv4 address, as deSEC sees it."""
        answer = self._get(Request(CHECK_URL), "the address check")

        try:
            address = ipaddress.ip_address(answer)
        except ValueError:
            raise DdnsError(f"the address check answered {answer[:40]!r}") from None

        if address.version != 4:
            raise DdnsError(f"the address check answered {address}, not IPv4")

        if any(address in network for network in _UNREACHABLE):
            raise DdnsError(f"the home's public address {address} can't be reached from the internet")

        return address

    def _get(self, request: Request, what: str) -> str:
        try:
            with self._opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                return response.read(_MAX_ANSWER_BYTES).decode("ascii", "replace").strip()
        except HTTPError as exc:
            raise DdnsError(self._refusal(what, exc.code)) from None
        except (URLError, OSError, HTTPException) as exc:
            raise DdnsError(f"{what} failed: {getattr(exc, 'reason', exc)}") from None

    @staticmethod
    def _refusal(what: str, code: int) -> str:
        reasons = {
            _UNAUTHORIZED: "deSEC refused the token",
            _NOT_FOUND: "deSEC has no such name for this token",
            _TOO_MANY_REQUESTS: f"{what} asked to wait (rate limit)",
        }
        return reasons.get(code, f"{what} answered HTTP {code}")


class DesecClient(AddressCheck):
    """The check service, and the update service for one token."""

    def __init__(self, token: str, opener=None) -> None:
        if not DdnsSettings.valid_token(token):
            raise ValueError("DesecClient needs a token")

        super().__init__(opener)
        self._token = token

    def update(self, name: str, address: ipaddress.IPv4Address) -> None:
        query = urlencode({"hostname": name, "myipv4": str(address), "myipv6": ""})
        request = Request(f"{UPDATE_URL}?{query}", headers={"Authorization": f"Token {self._token}"})

        answer = self._get(request, "deSEC")
        if answer != _GOOD:
            raise DdnsError(f"deSEC answered {answer[:40]!r}")
