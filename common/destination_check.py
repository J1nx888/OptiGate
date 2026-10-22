"""Does an intercepted plain-HTTP request really go to the site it names?
(internal #68)

authz_helper.py decides a plain-HTTP request on its Host header, while
Squid (intercept mode, `host_verify_strict off`) forwards it to the
address the device actually connected to. A device that names an allowed
site in Host but connects somewhere else -- a hosts-file entry, a
hand-made request -- would otherwise get the allowed site's verdict for
wherever it really went. check() closes that gap: the destination must
be one of the Host's own addresses.

Addresses come first from Quad9, the same resolvers Squid uses
(squid.conf.template's `dns_nameservers`, kept equal by
tests/test_destination_check.py). Big CDNs hand out one rotating address
of a pool per lookup -- measured on the smoke-test VM 2026-09-28:
connectivitycheck.gstatic.com has three, and the one a device had got
came back in only 2 of 20 Quad9 lookups -- so a Quad9 miss is followed
by asking AdGuard, the resolver the device itself used: its cache hands
back the very answer the device got. AdGuard is only the fallback so the
box's lookups rarely show in its query log (the Report sync skips
successful lookups from a client that isn't a device). Every address
seen for a name is remembered for REMEMBER_SECONDS.

Exempt: destinations that aren't public internet addresses (the router's
page, a printer, anything on the LAN -- names Quad9 can't resolve), and
IPv6 (not intercepted). A Host that is itself an IP address must equal
the destination.
"""
from __future__ import annotations

import ipaddress
import os
import secrets
import socket
import struct
import threading
import time

# Kept equal to squid.conf.template's dns_nameservers (tested).
RESOLVERS = ("9.9.9.10", "149.112.112.10")
# AdGuard's DNS listener on this box (the proxy runs with host networking);
# docker-compose.yml passes the same ADGUARD_DNS_PORT AdGuard binds.
ADGUARD_DNS = ("127.0.0.1", int(os.environ.get("ADGUARD_DNS_PORT", "5354")))
QUERY_TIMEOUT = 1.5
REMEMBER_SECONDS = 30 * 60
_MAX_REMEMBERED_NAMES = 5000

OK = "ok"
MISMATCH = "mismatch"
UNVERIFIED = "unverified"  # no resolver answered at all

_lock = threading.Lock()
_seen: dict[str, dict[str, float]] = {}  # name -> {address: last seen (monotonic)}


def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.split("."):
        raw = label.encode("idna") if label else b""
        if not raw or len(raw) > 63:
            raise ValueError(f"bad DNS name: {name!r}")
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def _skip_name(msg: bytes, pos: int) -> int:
    while True:
        length = msg[pos]
        if length & 0xC0 == 0xC0:  # compression pointer: two bytes, ends the name
            return pos + 2
        if length == 0:
            return pos + 1
        pos += 1 + length


def _parse_a_records(msg: bytes, query_id: int) -> set[str] | None:
    """The A records in a response to `query_id`: a set (empty for
    NXDOMAIN or no A records), or None if it isn't a usable answer."""
    if len(msg) < 12:
        return None
    rid, flags, qdcount, ancount = struct.unpack("!HHHH", msg[:8])
    if rid != query_id or not flags & 0x8000:
        return None
    rcode = flags & 0x000F
    if rcode == 3:  # NXDOMAIN
        return set()
    if rcode != 0:
        return None
    pos = 12
    for _ in range(qdcount):
        pos = _skip_name(msg, pos) + 4
    found = set()
    for _ in range(ancount):
        pos = _skip_name(msg, pos)
        rtype, _rclass, _ttl, rdlength = struct.unpack("!HHIH", msg[pos:pos + 10])
        pos += 10
        if rtype == 1 and rdlength == 4:
            found.add(socket.inet_ntoa(msg[pos:pos + 4]))
        pos += rdlength
    return found


def _query(server: str, name: str, port: int = 53) -> set[str] | None:
    """One A-record lookup of `name` at `server`; None on no usable answer."""
    query_id = secrets.randbits(16)
    packet = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0) + _encode_name(name) + struct.pack("!HH", 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(QUERY_TIMEOUT)
        try:
            sock.sendto(packet, (server, port))
            deadline = time.monotonic() + QUERY_TIMEOUT
            while time.monotonic() < deadline:
                data, addr = sock.recvfrom(4096)
                if addr[0] != server:
                    continue
                try:
                    answer = _parse_a_records(data, query_id)
                except (IndexError, struct.error):
                    return None
                if answer is not None:
                    return answer
        except OSError:  # includes socket.timeout
            return None
    return None


def resolve(name: str) -> set[str] | None:
    """A records for `name` from the first Quad9 resolver that answers;
    None if none did."""
    for server in RESOLVERS:
        answer = _query(server, name)
        if answer is not None:
            return answer
    return None


def resolve_via_adguard(name: str) -> set[str] | None:
    """A records for `name` from AdGuard, as the devices see them."""
    return _query(ADGUARD_DNS[0], name, ADGUARD_DNS[1])


def _remember(name: str, addresses: set[str], now: float) -> None:
    with _lock:
        if name not in _seen and len(_seen) >= _MAX_REMEMBERED_NAMES:
            _seen.clear()  # crude, but bounded; a cleared name just gets looked up again
        entry = _seen.setdefault(name, {})
        for address in addresses:
            entry[address] = now


def _remembered(name: str, now: float) -> set[str]:
    with _lock:
        entry = _seen.get(name, {})
        for address in [a for a, seen in entry.items() if now - seen > REMEMBER_SECONDS]:
            del entry[address]
        return set(entry)


def check(host: str, destination: str, resolver=resolve, fallback=resolve_via_adguard,
          clock=time.monotonic) -> str:
    """OK when `destination` (the address the device connected to) is one
    of `host`'s addresses or is exempt, MISMATCH when it isn't, and
    UNVERIFIED when no resolver answered."""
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
    now = clock()
    if destination in _remembered(host, now):
        return OK
    answered = False
    for lookup in (resolver, fallback):
        try:
            fresh = lookup(host)
        except ValueError:  # not a valid DNS name at all
            return MISMATCH
        if fresh is None:
            continue
        answered = True
        _remember(host, fresh, now)
        if destination in fresh:
            return OK
    return MISMATCH if answered else UNVERIFIED
