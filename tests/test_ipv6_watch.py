"""IPv6 watch: the host script that records IPv6 router advertisements
(diagnostic-poller/optigate-ipv6-watch.py) and the dashboard module that
decides what they mean (dashboard/ipv6_watch.py)."""
from __future__ import annotations

import errno
import importlib.util
import ipaddress
import os
import struct
from pathlib import Path

import pytest

import ipv6_watch

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "diagnostic-poller" / "optigate-ipv6-watch.py"
UNIT = (REPO / "diagnostic-poller" / "optigate-ipv6-watch.service").read_text(encoding="utf-8")
NOW = 1_800_000_000.0
ROUTER = "fe80::1"
IFINDEX = 2

_spec = importlib.util.spec_from_file_location("optigate_ipv6_watch_script", SCRIPT)
watch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(watch)


# ---- RA packet builders (RFC 4861 section 4.2 and the option formats) ----

def ra(lifetime=1800, flags=0, options=b""):
    return struct.pack("!BBHBBHII", 134, 0, 0, 64, flags, lifetime, 0, 0) + options


def opt_prefix(prefix, plen=64, flags=0xC0, valid=86400, preferred=14400):
    return struct.pack("!BBBBIII", 3, 4, plen, flags, valid, preferred, 0) + ipaddress.IPv6Address(prefix).packed


def opt_rdnss(*addrs, lifetime=3600):
    return struct.pack("!BBHI", 25, 1 + 2 * len(addrs), 0, lifetime) + b"".join(
        ipaddress.IPv6Address(a).packed for a in addrs)


def opt_lla(mac):
    return struct.pack("!BB", 1, 1) + bytes.fromhex(mac.replace(":", ""))


def opt_rio(prefix, plen, lifetime):
    return struct.pack("!BBBBI", 24, 3, plen, 0, lifetime) + ipaddress.IPv6Address(prefix).packed


def _watcher():
    return watch.Watcher("enp1s0", IFINDEX)


# ---- the host script ----

def test_parse_ra_reads_flags_prefixes_dns_routes_and_mac():
    packet = ra(1800, 0x80 | 0x40, opt_lla("94:a6:7e:00:11:22") + opt_prefix("2600:1700:abcd:1::")
                + opt_rdnss("2600:1700:abcd:1::1", "fd00::1") + opt_rio("fd12:3456::", 64, 1800))
    got = watch.parse_ra(packet)
    assert got["lifetime"] == 1800 and got["managed"] and got["other"]
    assert got["mac"] == "94:a6:7e:00:11:22"
    assert got["prefixes"] == [{"prefix": "2600:1700:abcd:1::/64", "autonomous": True, "onlink": True,
                                "valid": 86400, "preferred": 14400}]
    assert [d["address"] for d in got["dns"]] == ["2600:1700:abcd:1::1", "fd00::1"]
    assert got["routes"] == [{"prefix": "fd12:3456::/64", "lifetime": 1800}]


@pytest.mark.parametrize("packet", [
    b"",
    ra()[:15],
    struct.pack("!BB", 133, 0) + ra()[2:],               # a solicitation, not an advertisement
    struct.pack("!BB", 134, 1) + ra()[2:],               # nonzero code
    ra(options=struct.pack("!BB", 3, 0) + bytes(30)),    # zero-length option: invalid per RFC 4861
    ra(options=opt_prefix("2001:db8::")[:20]),           # option runs past the end
])
def test_parse_ra_rejects_malformed_packets(packet):
    assert watch.parse_ra(packet) is None


def test_parse_ra_skips_unknown_options():
    mtu = struct.pack("!BBHI", 5, 1, 0, 1500)
    assert watch.parse_ra(ra(options=mtu + opt_prefix("2001:db8::")))["prefixes"][0]["prefix"] == "2001:db8::/64"


def test_filter_passes_only_router_advertisements():
    words = struct.unpack("=8I", watch.ra_filter())
    passed = [t for t in range(256) if not words[t >> 5] & (1 << (t & 31))]
    assert passed == [134]


@pytest.mark.parametrize("source, scope, hop", [
    ("2001:db8::1", IFINDEX, 255),   # not link-local: can't be a router on this link
    (ROUTER, IFINDEX, 64),           # forwarded from elsewhere (hop limit decremented)
    (ROUTER, IFINDEX, None),         # hop limit unknown
    (ROUTER, IFINDEX + 1, 255),      # another interface
    ("not-an-address", IFINDEX, 255),
])
def test_handle_ignores_advertisements_that_did_not_come_from_this_link(source, scope, hop):
    w = _watcher()
    assert w.handle(ra(options=opt_prefix("2001:db8::")), source, scope, hop, NOW) is False
    assert w.routers == {}


def test_handle_records_and_merges_split_advertisements():
    w = _watcher()
    assert w.handle(ra(options=opt_lla("aa:bb:cc:dd:ee:ff") + opt_prefix("2001:db8:1::")), f"{ROUTER}%enp1s0",
                    IFINDEX, 255, NOW)
    assert w.handle(ra(options=opt_rdnss("2001:db8:1::1")), ROUTER, IFINDEX, 255, NOW + 5)
    # A later RA withdrawing the prefix (valid lifetime 0) drops it (internal #463).
    assert w.handle(ra(options=opt_prefix("2001:db8:1::", valid=0, preferred=0)), ROUTER, IFINDEX, 255, NOW + 9)
    r = w.routers[ROUTER]
    assert r["mac"] == "aa:bb:cc:dd:ee:ff" and r["count"] == 3
    assert r["first_seen"] == NOW and r["last_seen"] == NOW + 9
    assert r["prefixes"] == []
    assert [d["address"] for d in r["dns"]] == ["2001:db8:1::1"]


def test_an_option_whose_lifetime_runs_out_is_dropped():
    """internal #463: a router that stops naming a DNS server without withdrawing
    it kept it in the state until the router itself went silent."""
    w = _watcher()
    w.handle(ra(options=opt_rdnss("2001:db8:1::1", lifetime=60) + opt_prefix("2001:db8:1::", valid=0xFFFFFFFF)),
             ROUTER, IFINDEX, 255, NOW)

    w.forget_silent(NOW + 59)
    assert [d["address"] for d in w.routers[ROUTER]["dns"]] == ["2001:db8:1::1"]
    w.forget_silent(NOW + 60)
    assert w.routers[ROUTER]["dns"] == []
    assert len(w.routers[ROUTER]["prefixes"]) == 1, "an infinite lifetime never runs out"


def test_silent_routers_are_forgotten():
    w = _watcher()
    w.handle(ra(), ROUTER, IFINDEX, 255, NOW)
    w.forget_silent(NOW + watch.FORGET_AFTER)
    assert ROUTER in w.routers
    w.forget_silent(NOW + watch.FORGET_AFTER + 1)
    assert w.routers == {}


def test_default_route_iface_picks_the_lowest_metric_default():
    route = (
        "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
        "docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
        "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
        "enp1s0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
        "down0\t00000000\t0101A8C0\t0002\t0\t0\t1\t00000000\t0\t0\t0\n"
    )
    assert watch.default_route_iface(route) == "enp1s0"
    assert watch.default_route_iface("Iface\tDestination\n") == ""


def test_write_state_replaces_the_file_atomically(tmp_path):
    watch.write_state("1 x enp1s0\n", str(tmp_path))
    watch.write_state("2 y enp1s0\n", str(tmp_path))
    assert (tmp_path / "ipv6").read_text() == "2 y enp1s0\n"
    assert not (tmp_path / "ipv6.tmp").exists()


class _FakeSocket:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    def sendto(self, data, addr):
        if self.error:
            raise self.error
        self.sent.append((data, addr))


def test_solicit_sends_a_router_solicitation_to_all_routers():
    w, sock = _watcher(), _FakeSocket()
    watch.solicit(sock, w, NOW)
    assert sock.sent == [(bytes([133, 0, 0, 0, 0, 0, 0, 0]), ("ff02::2", 0, 0, IFINDEX))]
    assert w.last_solicit == NOW and w.solicit_result == "ok"
    watch.solicit(_FakeSocket(OSError(errno.EADDRNOTAVAIL, "x")), w, NOW + 300)
    assert w.solicit_result == os.strerror(errno.EADDRNOTAVAIL)


def test_unit_is_confined_to_the_raw_socket_capability():
    for needle in ("Restart=always", "WantedBy=multi-user.target",
                   "ExecStart=/usr/bin/python3 -I -B /usr/local/bin/optigate-ipv6-watch.py",
                   "User=optigate-diag", "AmbientCapabilities=CAP_NET_RAW", "CapabilityBoundingSet=CAP_NET_RAW",
                   "NoNewPrivileges=yes", "StateDirectory=optigate/diagnostics", "UMask=0022",
                   "ProtectSystem=strict", "RestrictAddressFamilies=AF_UNIX AF_INET6",
                   "SystemCallFilter=@system-service"):
        assert needle in UNIT
    assert "CAP_NET_ADMIN" not in UNIT


def test_script_never_changes_ipv6_settings():
    text = SCRIPT.read_text(encoding="utf-8")
    for forbidden in ("accept_ra", "disable_ipv6", "subprocess", "sudo"):
        assert forbidden not in text.split('"""', 2)[2]


def test_setup_installs_and_enables_the_watch():
    setup = (REPO / "setup.sh").read_text(encoding="utf-8")
    assert "install -m 755 diagnostic-poller/optigate-ipv6-watch.py /usr/local/bin/optigate-ipv6-watch.py" in setup
    assert "systemctl enable --now optigate-ipv6-watch.service" in setup
    assert "dashboard/ipv6_watch.py" in (REPO / "dashboard" / "Dockerfile").read_text(encoding="utf-8")


# ---- the dashboard module, fed by the script's own output ----

def _state(tmp_path, *packets, now=NOW, solicit="ok"):
    w = _watcher()
    for i, (source, packet) in enumerate(packets):
        assert w.handle(packet, source, IFINDEX, 255, now - 60 + i)
    w.last_solicit, w.solicit_result = now - 30, solicit
    path = tmp_path / "ipv6"
    path.write_text(w.render(now), encoding="ascii")
    return path


def test_nothing_announced_is_clear(tmp_path):
    current = ipv6_watch.status(_state(tmp_path), NOW)
    assert current["state"] == "clear" and current["findings"] == []
    assert current["report"]["iface"] == "enp1s0"
    assert ipv6_watch.last_asked(current) == {"at": "2027-01-15T07:59:30Z", "ok": True, "result": "ok"}


def test_a_router_handing_out_public_addresses_is_exposed(tmp_path):
    path = _state(tmp_path, (ROUTER, ra(1800, 0, opt_lla("94:a6:7e:00:11:22") + opt_prefix("2600:1700:abcd:1::"))))
    current = ipv6_watch.status(path, NOW)
    assert current["state"] == "exposed"
    [finding] = current["findings"]
    assert finding["key"] == f"internet:{ROUTER}" and finding["critical"]
    assert "fe80::1 (94:a6:7e:00:11:22) is offering IPv6 internet access (prefix 2600:1700:abcd:1::/64)" in finding["message"]
    [row] = ipv6_watch.rows(current)
    assert row["offers"] == "public addresses from 2600:1700:abcd:1::/64; a route to the internet"
    assert row["critical"] and row["last_seen"] == "2027-01-15T07:59:00Z"


def test_dhcpv6_managed_addresses_count_as_internet_access(tmp_path):
    current = ipv6_watch.status(_state(tmp_path, (ROUTER, ra(1800, 0x80))), NOW)
    assert current["state"] == "exposed"
    assert "addresses handed out by DHCPv6" in current["findings"][0]["message"]


def test_an_ipv6_dns_server_is_exposed_even_without_internet(tmp_path):
    current = ipv6_watch.status(_state(tmp_path, (ROUTER, ra(0, 0, opt_rdnss("fd00::1")))), NOW)
    assert current["state"] == "exposed"
    assert [f["key"] for f in current["findings"]] == [f"dns:{ROUTER}"]
    assert "without OptiGate's DNS filtering" in current["findings"][0]["message"]


def test_a_smart_home_hub_with_local_addresses_is_only_a_notice(tmp_path):
    # A Thread border router: no default route, a ULA prefix, a route to its mesh.
    hub = ra(0, 0, opt_prefix("fd4e:1a2b:3c4d:1::") + opt_rio("fd99:aaaa:bbbb::", 64, 1800))
    current = ipv6_watch.status(_state(tmp_path, ("fe80::2", hub)), NOW)
    assert current["state"] == "notice"
    [finding] = current["findings"]
    assert not finding["critical"]
    assert "only local addresses (fd4e:1a2b:3c4d:1::/64) and no route to the internet" in finding["message"]


def test_withdrawn_or_non_autonomous_public_prefixes_do_not_count(tmp_path):
    withdrawn = ra(1800, 0, opt_prefix("2001:db8:1::", valid=0, preferred=0))
    onlink_only = ra(1800, 0, opt_prefix("2001:db8:2::", flags=0x80))
    current = ipv6_watch.status(_state(tmp_path, ("fe80::3", withdrawn), ("fe80::4", onlink_only)), NOW)
    assert current["state"] == "notice"


def test_a_route_to_the_internet_counts_like_a_default_route(tmp_path):
    packet = ra(0, 0, opt_prefix("2001:db8:5::") + opt_rio("::", 0, 1800))
    assert ipv6_watch.status(_state(tmp_path, (ROUTER, packet)), NOW)["state"] == "exposed"


def test_status_stale_missing_and_garbled(tmp_path):
    path = _state(tmp_path)
    assert ipv6_watch.status(path, NOW + ipv6_watch.STALE_AFTER_SECONDS + 1)["state"] == "stale"
    assert ipv6_watch.status(tmp_path / "missing", NOW)["state"] == "not_installed"
    path.write_text("garbage\n")
    assert ipv6_watch.status(path, NOW)["state"] == "stale"


def test_failed_solicitation_is_reported(tmp_path):
    current = ipv6_watch.status(_state(tmp_path, solicit="Cannot assign requested address"), NOW)
    assert ipv6_watch.last_asked(current)["ok"] is False


def test_check_once_logs_each_finding_once_and_its_clearing(tmp_path, conn):
    db_conn = conn
    exposed = _state(tmp_path, (ROUTER, ra(1800, 0, opt_prefix("2600:1700:abcd:1::") + opt_rdnss("fd00::1"))))
    state = ipv6_watch.check_once(db_conn, None, exposed, NOW)
    state = ipv6_watch.check_once(db_conn, state, exposed, NOW)
    # A stale file changes nothing.
    state = ipv6_watch.check_once(db_conn, state, exposed, NOW + 3600)
    state = ipv6_watch.check_once(db_conn, state, _state(tmp_path), NOW)
    assert state == {}
    rows = db_conn.execute(
        "SELECT severity, message FROM system_events WHERE source = 'ipv6_watch' ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["error", "error", "recovery", "recovery"]
    assert "IPv6 internet access" in rows[0][1] and rows[2][1].startswith("No longer seen: ")
