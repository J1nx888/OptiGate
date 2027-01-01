#!/usr/bin/env python3
"""OptiGate IPv6 watch.

OptiGate filters IPv4 only: ARP interception, nftables, device bindings and
the DNS redirect are all IPv4. That is safe only while the network has no
IPv6 -- if the router (or anything else) starts announcing IPv6, devices
take IPv6 addresses and can reach dual-stack sites around every block,
and an announced IPv6 DNS server lets them look names up without OptiGate's DNS filtering.
The household router has IPv6 turned off, but a firmware update or a
factory reset can turn it back on without anyone noticing.

Every IPv6 network is set up by router advertisements (RAs): SLAAC and
DHCPv6 both start from one. So this listens for RAs on the LAN interface
and asks for them (a router solicitation) every 5 minutes, and records who
announced what. It changes nothing -- the box itself keeps ignoring RAs
(accept_ra=0); a raw ICMPv6 socket gets a copy of each one regardless.

State: $OG_DIAG_STATE_DIR/ipv6 (default /var/lib/optigate/diagnostics),
rewritten every 10 seconds, read by the dashboard's ipv6_watch.py, which
decides what is a problem. Format, tab-separated after the header line:
  EPOCH ISO8601 IFACE
  solicit  EPOCH  ok|ERROR           the last router solicitation sent
  router   SRC  MAC|-  LIFETIME  M  O  FIRST_SEEN  LAST_SEEN  COUNT
  prefix   SRC  PREFIX/LEN  AUTONOMOUS  ONLINK  VALID  PREFERRED
  route    SRC  PREFIX/LEN  LIFETIME        (route information option)
  dns      SRC  ADDRESS  LIFETIME            (RDNSS option)
M/O/AUTONOMOUS/ONLINK are 1 or 0; lifetimes are seconds. A router not
heard from for 15 minutes (three solicitations) is dropped.

Run by optigate-ipv6-watch.service as the unprivileged optigate-diag
account with CAP_NET_RAW only (for the raw socket).
"""
from __future__ import annotations

import ipaddress
import os
import select
import socket
import struct
import sys
import time

STATE_DIR = os.environ.get("OG_DIAG_STATE_DIR", "/var/lib/optigate/diagnostics")
STATE_NAME = "ipv6"
IFACE_OVERRIDE = os.environ.get("OG_IPV6_IFACE", "")
PROC_ROUTE = "/proc/net/route"
SYS_NET = "/sys/class/net"

SOLICIT_EVERY = 300   # seconds between router solicitations
WRITE_EVERY = 10      # seconds between state-file rewrites (the heartbeat)
FORGET_AFTER = 900    # a router silent this long is dropped

ND_ROUTER_SOLICIT = 133
ND_ROUTER_ADVERT = 134
ICMP6_FILTER = 1      # <netinet/icmp6.h>; not exported by Python's socket module
ALL_ROUTERS = "ff02::2"

OPT_SOURCE_LLADDR = 1
OPT_PREFIX_INFO = 3
OPT_ROUTE_INFO = 24
OPT_RDNSS = 25


def log(message: str) -> None:
    print(message, flush=True)


def default_route_iface(route_text: str) -> str:
    """The interface of the IPv4 default route with the lowest metric (the
    same interface the diagnostic poller and NIC tuning pick), or ""."""
    best = None
    for line in route_text.splitlines()[1:]:
        f = line.split()
        if len(f) < 8 or f[1] != "00000000" or f[7] != "00000000":
            continue
        try:
            flags, metric = int(f[3], 16), int(f[6])
        except ValueError:
            continue
        if not flags & 0x1:  # RTF_UP
            continue
        if best is None or metric < best[0]:
            best = (metric, f[0])
    return best[1] if best else ""


def pick_iface() -> str:
    if IFACE_OVERRIDE:
        return IFACE_OVERRIDE
    try:
        with open(PROC_ROUTE, encoding="ascii") as f:
            return default_route_iface(f.read())
    except OSError:
        return ""


def ifindex(iface: str) -> int:
    with open(os.path.join(SYS_NET, iface, "ifindex"), encoding="ascii") as f:
        return int(f.read().strip())


def ra_filter() -> bytes:
    """An ICMP6_FILTER passing only router advertisements (a set bit blocks)."""
    words = [0xFFFFFFFF] * 8
    words[ND_ROUTER_ADVERT >> 5] &= ~(1 << (ND_ROUTER_ADVERT & 31)) & 0xFFFFFFFF
    return struct.pack("=8I", *words)


def _network(raw: bytes, length: int) -> str:
    raw = (raw + bytes(16))[:16]
    return str(ipaddress.IPv6Network((raw, min(length, 128)), strict=False))


def parse_ra(data: bytes) -> dict | None:
    """A router advertisement's contents, or None if it isn't a well-formed
    one (RFC 4861 section 6.1.2: a zero-length option invalidates it)."""
    if len(data) < 16 or data[0] != ND_ROUTER_ADVERT or data[1] != 0:
        return None
    flags = data[5]
    (lifetime,) = struct.unpack("!H", data[6:8])
    ra = {"lifetime": lifetime, "managed": bool(flags & 0x80), "other": bool(flags & 0x40),
          "mac": None, "prefixes": [], "routes": [], "dns": []}
    i = 16
    while i < len(data):
        if i + 2 > len(data):
            return None
        kind, length = data[i], data[i + 1] * 8
        if length == 0 or i + length > len(data):
            return None
        opt = data[i:i + length]
        if kind == OPT_SOURCE_LLADDR and length >= 8:
            ra["mac"] = ":".join(f"{b:02x}" for b in opt[2:8])
        elif kind == OPT_PREFIX_INFO and length == 32:
            valid, preferred = struct.unpack("!II", opt[4:12])
            ra["prefixes"].append({
                "prefix": _network(opt[16:32], opt[2]),
                "autonomous": bool(opt[3] & 0x40), "onlink": bool(opt[3] & 0x80),
                "valid": valid, "preferred": preferred,
            })
        elif kind == OPT_ROUTE_INFO and length in (8, 16, 24):
            (route_lifetime,) = struct.unpack("!I", opt[4:8])
            ra["routes"].append({"prefix": _network(opt[8:], opt[2]), "lifetime": route_lifetime})
        elif kind == OPT_RDNSS and length >= 24:
            (dns_lifetime,) = struct.unpack("!I", opt[4:8])
            for j in range(8, length - 15, 16):
                ra["dns"].append({"address": str(ipaddress.IPv6Address(opt[j:j + 16])),
                                  "lifetime": dns_lifetime})
        i += length
    return ra


# An option lifetime of all ones means "forever" (RFC 4861 section 4.6.2).
INFINITE_LIFETIME = 0xFFFFFFFF


def _merge(old: list[dict], new: list[dict], key: str, lifetime: str, now: float) -> list[dict]:
    """Items from `new` replace same-keyed ones in `old` (a router may split
    its options across several RAs). One withdrawn (lifetime 0) or whose
    lifetime has run out since it was heard is dropped (internal #463)."""
    merged = {item[key]: item for item in old}
    merged.update({item[key]: {**item, "heard": now} for item in new})
    return [item for item in merged.values() if _still_valid(item, lifetime, now)]


# Each kind of option a router state keeps: (its list, the field naming
# one, the field holding its lifetime).
_OPTIONS = (("prefixes", "prefix", "valid"), ("routes", "prefix", "lifetime"), ("dns", "address", "lifetime"))


def _still_valid(item: dict, lifetime: str, now: float) -> bool:
    seconds = item[lifetime]
    return seconds == INFINITE_LIFETIME or now - item["heard"] < seconds


class Watcher:
    """Everything heard on one interface, independent of the socket."""

    def __init__(self, iface: str, index: int):
        self.iface = iface
        self.index = index
        self.routers: dict[str, dict] = {}
        self.last_solicit: float | None = None
        self.solicit_result = "ok"

    def handle(self, data: bytes, source: str, scope_id: int, hop_limit: int | None, now: float) -> bool:
        """Records one received packet; False if it was ignored. Only RAs a
        router on this link could have sent count: hop limit 255 and a
        link-local source on this interface (RFC 4861 section 6.1.2)."""
        source = source.split("%", 1)[0]
        try:
            if not ipaddress.IPv6Address(source).is_link_local:
                return False
        except ValueError:
            return False
        if scope_id != self.index or hop_limit != 255:
            return False
        ra = parse_ra(data)
        if ra is None:
            return False
        known = self.routers.get(source)
        if known is None:
            log(f"router advertisement from {source} ({ra['mac'] or 'no MAC given'}): lifetime {ra['lifetime']}s, "
                f"managed={int(ra['managed'])}, prefixes={[p['prefix'] for p in ra['prefixes']]}, "
                f"dns={[d['address'] for d in ra['dns']]}")
            known = {"first_seen": now, "count": 0, "prefixes": [], "routes": [], "dns": []}
            self.routers[source] = known
        known.update({
            "mac": ra["mac"] or known.get("mac"), "lifetime": ra["lifetime"],
            "managed": ra["managed"], "other": ra["other"], "last_seen": now,
            "count": known["count"] + 1,
            **{name: _merge(known[name], ra[name], key, lifetime, now) for name, key, lifetime in _OPTIONS},
        })
        return True

    def forget_silent(self, now: float) -> None:
        """Routers not heard from for FORGET_AFTER, and options whose
        lifetime has run out on the routers still heard."""
        for source in [s for s, r in self.routers.items() if now - r["last_seen"] > FORGET_AFTER]:
            log(f"router {source} not heard from for {FORGET_AFTER}s -- forgotten")
            del self.routers[source]
        for known in self.routers.values():
            for name, key, lifetime in _OPTIONS:
                known[name] = _merge(known[name], [], key, lifetime, now)

    def render(self, now: float) -> str:
        iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        lines = [f"{int(now)} {iso} {self.iface or 'none'}"]
        if self.last_solicit is not None:
            lines.append(f"solicit\t{int(self.last_solicit)}\t{self.solicit_result}")
        for source in sorted(self.routers):
            r = self.routers[source]
            lines.append("\t".join(str(v) for v in (
                "router", source, r["mac"] or "-", r["lifetime"], int(r["managed"]), int(r["other"]),
                int(r["first_seen"]), int(r["last_seen"]), r["count"])))
            for p in r["prefixes"]:
                lines.append("\t".join(str(v) for v in (
                    "prefix", source, p["prefix"], int(p["autonomous"]), int(p["onlink"]), p["valid"], p["preferred"])))
            for rt in r["routes"]:
                lines.append(f"route\t{source}\t{rt['prefix']}\t{rt['lifetime']}")
            for d in r["dns"]:
                lines.append(f"dns\t{source}\t{d['address']}\t{d['lifetime']}")
        return "\n".join(lines) + "\n"


def write_state(text: str, state_dir: str = STATE_DIR) -> None:
    path = os.path.join(state_dir, STATE_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="ascii") as f:
        f.write(text)
    os.replace(tmp, path)


def open_socket(index: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET6, socket.SOCK_RAW, socket.IPPROTO_ICMPV6)
    sock.setsockopt(socket.IPPROTO_ICMPV6, ICMP6_FILTER, ra_filter())
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_RECVHOPLIMIT, 1)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, 255)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_IF, index)
    return sock


def solicit(sock: socket.socket, watcher: Watcher, now: float) -> None:
    """Asks every router on the link to advertise now (the kernel fills in
    the ICMPv6 checksum on a raw ICMPv6 socket)."""
    watcher.last_solicit = now
    try:
        sock.sendto(struct.pack("!BBHI", ND_ROUTER_SOLICIT, 0, 0, 0), (ALL_ROUTERS, 0, 0, watcher.index))
        watcher.solicit_result = "ok"
    except OSError as e:
        result = (os.strerror(e.errno) if e.errno else str(e)).replace("\t", " ")
        if result != watcher.solicit_result:
            log(f"router solicitation on {watcher.iface} failed: {result}")
        watcher.solicit_result = result


def receive(sock: socket.socket, watcher: Watcher, now: float) -> None:
    data, ancdata, _flags, addr = sock.recvmsg(4096, socket.CMSG_SPACE(4))
    hop_limit = None
    for level, kind, value in ancdata:
        if level == socket.IPPROTO_IPV6 and kind == socket.IPV6_HOPLIMIT and len(value) >= 4:
            (hop_limit,) = struct.unpack("=i", value[:4])
    watcher.handle(data, addr[0], addr[3], hop_limit, now)


def main() -> int:
    iface = pick_iface()
    if not iface:
        log("no default-route interface found; retrying in 30s")
        time.sleep(30)
        return 1
    index = ifindex(iface)
    sock = open_socket(index)
    watcher = Watcher(iface, index)
    log(f"watching {iface} (ifindex {index}) for IPv6 router advertisements")
    next_solicit = next_write = next_iface_check = 0.0
    while True:
        now = time.time()
        if now >= next_iface_check:
            next_iface_check = now + SOLICIT_EVERY
            current = pick_iface()
            if current and current != iface:
                log(f"default route moved from {iface} to {current}; restarting")
                return 1  # systemd restarts it on the new interface
        if now >= next_solicit:
            solicit(sock, watcher, now)
            next_solicit = now + SOLICIT_EVERY
        if now >= next_write:
            watcher.forget_silent(now)
            write_state(watcher.render(now))
            next_write = now + WRITE_EVERY
        timeout = max(0.0, min(next_solicit, next_write) - time.time())
        ready, _, _ = select.select([sock], [], [], timeout)
        if ready:
            receive(sock, watcher, time.time())


if __name__ == "__main__":
    sys.exit(main())
