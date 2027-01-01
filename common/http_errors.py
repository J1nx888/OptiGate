#!/usr/bin/env python3
"""What the network clients share about a refused request."""
from __future__ import annotations

import http.client
from urllib.error import HTTPError


def error_body(exc: HTTPError, max_bytes: int) -> bytes:
    """The start of an error reply's body. Reading it can itself time out or
    reset: then it is empty, and the caller still has the status (internal #463)."""
    try:
        return exc.read(max_bytes)
    except (OSError, http.client.HTTPException):
        return b""
