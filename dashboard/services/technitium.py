"""The dashboard's handle on Technitium's API (docs/server/technitium.md):
the loopback URL from TECHNITIUM_API_PORT and the static token Technitium's
entrypoint writes to /auth/api-token (the optigate_technitium_auth volume,
mounted read-only; TECHNITIUM_API_TOKEN_FILE overrides the path). The token
stays inside the TechnitiumClient: no view, log line or error message
includes it."""
from __future__ import annotations

import os
from typing import Mapping

import dns_layout
import plain_number
import technitium_client
from technitium_client import TechnitiumClient

# The Health page waits on this check; Technitium answers it on loopback in
# milliseconds, and a hung server must not hold a request for long.
HEALTH_CHECK_TIMEOUT = 2.0


class TechnitiumEndpoint:
    """Where the dashboard reaches Technitium's API, read from the environment."""

    def __init__(self, environ: Mapping[str, str] = os.environ) -> None:
        port = plain_number.parse(environ.get("TECHNITIUM_API_PORT", ""))
        if port is None or not dns_layout.is_port(port):
            port = dns_layout.DEFAULT_API_PORT

        self._url = f"http://127.0.0.1:{port}"
        self._token_file = environ.get("TECHNITIUM_API_TOKEN_FILE", "").strip() or dns_layout.DEFAULT_API_TOKEN_FILE

    @property
    def url(self) -> str:
        """http://127.0.0.1:<TECHNITIUM_API_PORT>, or the default port when the variable is unset or
        not a port number."""
        return self._url

    @property
    def token_file(self) -> str:
        """TECHNITIUM_API_TOKEN_FILE, or /auth/api-token."""
        return self._token_file

    def client(self, timeout: float = technitium_client.DEFAULT_TIMEOUT) -> TechnitiumClient | None:
        """A client that reads the token file, or None while that file holds no usable token (Health
        reports it as `token_missing`)."""
        if technitium_client.read_token(self._token_file) is None:
            return None
        return TechnitiumClient(self._url, self._token_file, timeout=timeout)
