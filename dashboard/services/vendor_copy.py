"""OptiGate's own stored copy of a vendor's player script (internal #463): the
Watch page loads each video integration's player scripts from its own
origin, and every copy is kept the same way."""
from __future__ import annotations

import http.client
import logging
import threading
from typing import Callable
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

log = logging.getLogger("dashboard.vendor_copy")

# What a download can raise besides the copy's own error.
FETCH_ERRORS = (URLError, TimeoutError, OSError, http.client.HTTPException, UnicodeDecodeError)


class VendorCopy:
    """Downloads without the proxy and with a size cap, and refreshes a
    stale copy one caller at a time while the others use what is stored.
    A refresh that fails is logged, and what is stored keeps being used.
    `opener` is the one network entry point (tests patch its open)."""

    USER_AGENT = "Mozilla/5.0 (OptiGate)"

    def __init__(self, what: str, *, max_bytes: int, timeout: float, error: type[Exception]) -> None:
        self.opener = build_opener(ProxyHandler({}))
        self._what = what
        self._max_bytes = max_bytes
        self._timeout = timeout
        self._error = error
        self._lock = threading.Lock()

    def fetch(self, url: str) -> bytes:
        request = Request(url, headers={"User-Agent": self.USER_AGENT})
        with self.opener.open(request, timeout=self._timeout) as response:
            body = response.read(self._max_bytes + 1)
        if len(body) > self._max_bytes:
            raise self._error(f"{url} is unexpectedly large")
        return body

    def refresh_unless_busy(self, refresh: Callable[[], None]) -> None:
        """Runs `refresh` for a stale copy, unless another caller already
        is: that caller then uses what is stored."""
        if not self._lock.acquire(blocking=False):
            return

        try:
            refresh()
        except (self._error, *FETCH_ERRORS) as exc:
            log.warning("could not refresh %s: %s", self._what, exc)
        finally:
            self._lock.release()
