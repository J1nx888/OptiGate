"""Does an intercepted plain-HTTP request really go to the site it names?
(internal #68)

authz_helper.py decides a plain-HTTP request on its Host header, while
Squid (intercept mode, `host_verify_strict off`) forwards it to the
address the device actually connected to. A device that names an allowed
site in Host but connects somewhere else -- a hosts-file entry, a
hand-made request -- would otherwise get the allowed site's verdict for
wherever it really went. DestinationCheck closes that gap: the
destination must be one of the Host's own addresses.

The addresses come from Technitium's box-only listener
(dns_layout.BOX_RESOLVER, LOOKUPS), which Squid's dns_nameservers names
too (proxy/squid.conf.template; kept equal by
tests/test_destination_check.py). Big CDNs hand out one rotating address
of a pool per lookup -- measured on the smoke-test VM 2026-09-28:
connectivitycheck.gstatic.com has three, and the one a device had got
came back in only 2 of 20 Quad9 lookups -- so the check must reach the
very answer the device got: the box listener answers from the cache the
devices' own lookups fill, and OptiGate's DNS plugin never filters a
lookup from the box.

Every address seen for a name is remembered for REMEMBER_SECONDS, for a
device that keeps using an address after the cache has moved on.

Exempt: destinations that aren't public internet addresses (the router's
page, a printer, anything on the LAN -- names public DNS can't resolve), and
IPv6 (not intercepted). A Host that is itself an IP address must equal
the destination.
"""
from __future__ import annotations

import ipaddress
import socket
import struct
import threading
import time
from typing import Callable, Protocol

import dns_layout
from dns_wire import RCODE_NOERROR, RCODE_NXDOMAIN, TYPE_A, WireQuestion

# Quad9's plain-DNS addresses: QUAD9 below, for common/yt_restricted.py,
# which must not ask the household's own DNS.
RESOLVERS = ("9.9.9.10", "149.112.112.10")
# Technitium's box-only listener. Squid's dns_nameservers takes no port,
# hence 53.
BOX_RESOLVER = dns_layout.BOX_RESOLVER
QUERY_TIMEOUT = 1.5
REMEMBER_SECONDS = 30 * 60
_MAX_REMEMBERED_NAMES = 5000

OK = "ok"
MISMATCH = "mismatch"
UNVERIFIED = "unverified"  # no resolver answered at all

# The largest UDP answer read.
_MAX_RESPONSE = 4096


class Lookup(Protocol):
    def __call__(self, name: str) -> set[str] | None: ...


class ARecordQuery:
    """One A-record question for a name, and the reading of a response to it. A name that isn't a
    DNS name raises ValueError."""

    def __init__(self, name: str, query_id: int | None = None) -> None:
        self._question = WireQuestion(name, TYPE_A, query_id)

    @property
    def packet(self) -> bytes:
        return self._question.packet

    def answer(self, msg: bytes) -> set[str] | None:
        """The A records in a response to this query: a set (empty for NXDOMAIN or no A records), or
        None if it isn't a usable answer. A truncated message raises IndexError or struct.error."""
        answer = self._question.answer(msg)
        if answer is None or answer.rcode not in (RCODE_NOERROR, RCODE_NXDOMAIN):
            return None
        return answer.addresses() if answer.rcode == RCODE_NOERROR else set()


class DnsLookup:
    """A-record lookups at one DNS server over UDP; None on no usable answer."""

    def __init__(self, server: str, port: int = dns_layout.PLAIN_DNS_PORT, timeout: float = QUERY_TIMEOUT) -> None:
        self._server = server
        self._port = port
        self._timeout = timeout

    @property
    def address(self) -> tuple[str, int]:
        return self._server, self._port

    def __call__(self, name: str) -> set[str] | None:
        question = ARecordQuery(name)

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(self._timeout)
            try:
                sock.sendto(question.packet, self.address)
                deadline = time.monotonic() + self._timeout
                while time.monotonic() < deadline:
                    data, addr = sock.recvfrom(_MAX_RESPONSE)
                    if addr[0] != self._server:
                        continue
                    try:
                        answer = question.answer(data)
                    except (IndexError, struct.error):
                        return None
                    if answer is not None:
                        return answer
            except OSError:  # includes socket.timeout
                return None

        return None

    def __eq__(self, other: object) -> bool:
        return isinstance(other, DnsLookup) and (self.address, self._timeout) == (other.address, other._timeout)

    def __hash__(self) -> int:
        return hash((self.address, self._timeout))


class FirstAnswer:
    """The answer of the first lookup that gives one; None if none did."""

    def __init__(self, lookups: tuple[Lookup, ...]) -> None:
        self._lookups = lookups

    def __call__(self, name: str) -> set[str] | None:
        for lookup in self._lookups:
            answer = lookup(name)
            if answer is not None:
                return answer
        return None

    def __eq__(self, other: object) -> bool:
        return isinstance(other, FirstAnswer) and self._lookups == other._lookups

    def __hash__(self) -> int:
        return hash(self._lookups)


QUAD9 = FirstAnswer(tuple(DnsLookup(server) for server in RESOLVERS))
# What the check asks: Technitium's box listener.
LOOKUPS: tuple[Lookup, ...] = (DnsLookup(*BOX_RESOLVER),)


class SeenAddresses:
    """Every address seen for a name, kept REMEMBER_SECONDS; bounded, and shared by the helper's threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: dict[str, dict[str, float]] = {}  # name -> {address: last seen (monotonic)}

    def remember(self, name: str, addresses: set[str], now: float) -> None:
        with self._lock:
            if name not in self._seen and len(self._seen) >= _MAX_REMEMBERED_NAMES:
                self._seen.clear()  # crude, but bounded; a cleared name just gets looked up again
            entry = self._seen.setdefault(name, {})
            for address in addresses:
                entry[address] = now

    def remembered(self, name: str, now: float) -> set[str]:
        with self._lock:
            entry = self._seen.get(name, {})
            for address in [a for a, seen in entry.items() if now - seen > REMEMBER_SECONDS]:
                del entry[address]
            return set(entry)


class DestinationCheck:
    """OK when the address a device connected to is one of the Host's addresses or is exempt,
    MISMATCH when it isn't, and UNVERIFIED when no resolver answered."""

    def __init__(self, seen: SeenAddresses, clock: Callable[[], float] = time.monotonic) -> None:
        self._seen = seen
        self._clock = clock

    def check(self, host: str, destination: str, resolvers: tuple[Lookup, ...]) -> str:
        try:
            dst = ipaddress.ip_address(destination)
        except ValueError:
            return UNVERIFIED
        if dst.version != 4 or not dst.is_global:
            return OK

        host = host.strip().rstrip(".").lower()
        try:
            return OK if ipaddress.ip_address(host.strip("[]")) == dst else MISMATCH
        except ValueError:
            pass

        now = self._clock()
        if destination in self._seen.remembered(host, now):
            return OK

        return self._looked_up(host, destination, resolvers, now)

    def _looked_up(self, host: str, destination: str, resolvers: tuple[Lookup, ...], now: float) -> str:
        answered = False
        for lookup in resolvers:
            try:
                fresh = lookup(host)
            except ValueError:  # not a valid DNS name at all
                return MISMATCH
            if fresh is None:
                continue

            answered = True
            self._seen.remember(host, fresh, now)
            if destination in fresh:
                return OK

        return MISMATCH if answered else UNVERIFIED
