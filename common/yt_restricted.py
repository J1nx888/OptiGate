"""YouTube's Restricted Mode, seen from the address a device connected to
(internal #336).

Restricted Mode by DNS works by answering YouTube's names with the address
of restrict.youtube.com (strict) or restrictmoderate.youtube.com
(moderate). A DNS server's SafeSearch can do it, and so can an app on the device
rewriting answers. The device then opens its TLS connection to that
address with the usual name, so the proxy still decrypts and checks it:
authz_helper.py sees the address as `local_ip` (Squid's %>la, recovered
with SO_ORIGINAL_DST in intercept mode).

Restricted Mode refuses some videos and plays others, so a kid sees "This
video can't play" for a few approved videos and nothing else. The proxy
logs a REASON row next to the video's own when a Watch-page embed arrives
at one of these addresses, and the Watch page explains the failure.

Diagnostic only: it never changes a verdict, and when it can't tell (the
names haven't resolved yet, or can't) it says nothing. The addresses come
from DNS rather than being written down here, resolved through Quad9 like
destination_check.py's own lookups (not the household's DNS, which may be
the one rewriting), on a background thread so a decision never waits for
it.
"""
from __future__ import annotations

import ipaddress
import logging
import threading
import time
from typing import Callable

import destination_check

log = logging.getLogger("yt_restricted")

REASON = "yt_restricted_mode"

# Strict, then moderate. A REASON row's domain is the name the address
# belongs to, not the embed host: the access-log dedupe doesn't key on the
# reason, so a row under the embed host would collapse into the video's own.
NAMES = ("restrict.youtube.com", "restrictmoderate.youtube.com")

REFRESH_SECONDS = 6 * 60 * 60
RETRY_SECONDS = 10 * 60


def _in_background(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="yt-restricted-mode", daemon=True).start()


class RestrictedModeAddresses:
    """The IPv4 addresses behind NAMES, refreshed in the background. Only
    IPv4: interception decrypts IPv4 only (the sni-router's bump_v4), so
    an IPv6 address never reaches the check."""

    def __init__(
        self,
        resolve: Callable[[str], set[str] | None] = destination_check.QUAD9,
        clock: Callable[[], float] = time.monotonic,
        start: Callable[[Callable[[], None]], None] = _in_background,
    ) -> None:
        self._resolve = resolve
        self._clock = clock
        self._start = start
        self._lock = threading.Lock()
        self._by_address: dict[str, str] = {}
        self._next_refresh = 0.0
        self._refreshing = False

    def name_for(self, address: str) -> str | None:
        """The Restricted Mode name `address` belongs to, or None (also
        while the names haven't resolved yet). Never raises, never waits."""
        try:
            canonical = str(ipaddress.ip_address(address))
        except ValueError:
            return None
        self.refresh_if_due()
        with self._lock:
            return self._by_address.get(canonical)

    def refresh_if_due(self) -> None:
        """Start a background lookup when the addresses are due one."""
        with self._lock:
            if self._refreshing or self._clock() < self._next_refresh:
                return
            self._refreshing = True
        try:
            self._start(self._refresh)
        except Exception:  # no thread: try again later
            log.warning("the Restricted Mode addresses couldn't be looked up", exc_info=True)
            with self._lock:
                self._refreshing = False
                self._next_refresh = self._clock() + RETRY_SECONDS

    def _refresh(self) -> None:
        found: dict[str, str] = {}
        complete = True
        for name in NAMES:
            try:
                answer = self._resolve(name)
            except Exception:
                log.warning("the address of %s couldn't be looked up", name, exc_info=True)
                answer = None
            if not answer:
                complete = False
                continue
            for address in answer:
                found[address] = name
        with self._lock:
            # A name that didn't answer keeps what it had.
            if not complete:
                found = {**self._by_address, **found}
            self._by_address = found
            self._next_refresh = self._clock() + (REFRESH_SECONDS if complete else RETRY_SECONDS)
            self._refreshing = False


# One per helper process.
ADDRESSES = RestrictedModeAddresses()
