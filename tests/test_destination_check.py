"""common/destination_check.py: plain HTTP must really go to the site its
Host header names (internal #68). No network: the resolver is injected, and the
DNS parser is fed hand-built responses."""
from __future__ import annotations

import re
import socket
import struct
from pathlib import Path

import pytest

import destination_check as dc

SQUID_CONF = Path(__file__).resolve().parent.parent / "proxy" / "squid.conf.template"


@pytest.fixture(autouse=True)
def _forget():
    dc._seen.clear()
    yield
    dc._seen.clear()


class FakeResolver:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, name):
        self.calls += 1
        return self.answers.pop(0) if self.answers else None


def test_resolvers_match_squids_own():
    line = next(l for l in SQUID_CONF.read_text(encoding="utf-8").splitlines() if l.startswith("dns_nameservers"))
    assert tuple(line.split()[1:]) == dc.RESOLVERS


def test_destination_among_the_hosts_addresses_is_ok():
    fallback = FakeResolver()
    assert dc.check("example.com", "93.184.215.14", resolver=FakeResolver({"93.184.215.14"}),
                    fallback=fallback) == dc.OK
    assert fallback.calls == 0  # AdGuard only asked on a miss


def test_destination_not_among_them_is_a_mismatch():
    fallback = FakeResolver({"93.184.215.14"})
    assert dc.check("example.com", "45.33.32.156", resolver=FakeResolver({"93.184.215.14"}),
                    fallback=fallback) == dc.MISMATCH
    assert fallback.calls == 1  # asked AdGuard before calling it a mismatch


def test_a_rotating_pool_is_caught_by_adguards_answer():
    """Quad9 handed out another address of the pool; AdGuard's cache has
    the one the device got."""
    assert dc.check("connectivitycheck.gstatic.com", "64.233.180.94",
                    resolver=FakeResolver({"172.253.115.94"}), fallback=FakeResolver({"64.233.180.94"})) == dc.OK


def test_addresses_seen_earlier_are_remembered():
    dc.check("cdn.example", "8.8.4.4", resolver=FakeResolver({"8.8.4.4"}), fallback=FakeResolver())
    resolver, fallback = FakeResolver(), FakeResolver()
    assert dc.check("cdn.example", "8.8.4.4", resolver=resolver, fallback=fallback) == dc.OK
    assert resolver.calls == fallback.calls == 0


def test_every_address_seen_counts_later():
    dc.check("cdn.example", "8.8.4.4", resolver=FakeResolver({"1.1.1.1"}), fallback=FakeResolver({"8.8.4.4"}))
    assert dc.check("cdn.example", "1.1.1.1", resolver=FakeResolver(), fallback=FakeResolver()) == dc.OK


def test_remembered_addresses_expire():
    now = [1000.0]
    dc.check("cdn.example", "8.8.4.4", resolver=FakeResolver({"8.8.4.4"}), fallback=FakeResolver(),
             clock=lambda: now[0])
    now[0] += dc.REMEMBER_SECONDS + 1
    assert dc.check("cdn.example", "8.8.4.4", resolver=FakeResolver({"1.1.1.1"}), fallback=FakeResolver({"1.1.1.1"}),
                    clock=lambda: now[0]) == dc.MISMATCH


def test_no_answer_at_all_is_unverified():
    assert dc.check("example.com", "93.184.215.14", resolver=FakeResolver(None), fallback=FakeResolver(None)) \
        == dc.UNVERIFIED


def test_one_answering_resolver_is_enough():
    assert dc.check("example.com", "93.184.215.14", resolver=FakeResolver(None),
                    fallback=FakeResolver({"93.184.215.14"})) == dc.OK
    assert dc.check("example.org", "45.33.32.156", resolver=FakeResolver({"93.184.215.14"}),
                    fallback=FakeResolver(None)) == dc.MISMATCH


def test_nxdomain_is_a_mismatch():
    assert dc.check("no-such.example", "93.184.215.14", resolver=FakeResolver(set()), fallback=FakeResolver(set())) \
        == dc.MISMATCH


@pytest.mark.parametrize("destination", ["192.168.1.1", "10.0.0.5", "172.16.3.4", "127.0.0.1", "169.254.1.1",
                                         "100.64.0.1", "2001:db8::1"])
def test_local_and_ipv6_destinations_are_exempt(destination):
    resolver = FakeResolver()
    assert dc.check("printer.local", destination, resolver=resolver, fallback=resolver) == dc.OK
    assert resolver.calls == 0


@pytest.mark.parametrize("host, verdict", [("93.184.215.14", dc.OK), ("45.33.32.156", dc.MISMATCH)])
def test_an_ip_address_host_must_be_the_destination(host, verdict):
    assert dc.check(host, "93.184.215.14", resolver=FakeResolver(), fallback=FakeResolver()) == verdict


def test_host_is_normalised():
    assert dc.check("Example.COM.", "93.184.215.14", resolver=FakeResolver({"93.184.215.14"}),
                    fallback=FakeResolver()) == dc.OK


@pytest.mark.parametrize("host", ["", "a" * 64 + ".example", "bad..example"])
def test_a_host_that_is_not_a_dns_name_is_a_mismatch(host):
    assert dc.check(host, "93.184.215.14") == dc.MISMATCH


def test_a_garbled_destination_is_unverified():
    assert dc.check("example.com", "not-an-ip", resolver=FakeResolver(), fallback=FakeResolver()) == dc.UNVERIFIED


# ---- DNS response parsing ----

def _response(query_id, answers, rcode=0, question="www.example.com"):
    qname = dc._encode_name(question)
    msg = struct.pack("!HHHHHH", query_id, 0x8180 | rcode, 1, len(answers), 0, 0) + qname + struct.pack("!HH", 1, 1)
    for rtype, rdata in answers:
        msg += b"\xc0\x0c" + struct.pack("!HHIH", rtype, 1, 300, len(rdata)) + rdata
    return msg


def test_parses_a_records_after_a_cname():
    cname = dc._encode_name("edge.example.net")
    msg = _response(7, [(5, cname), (1, socket.inet_aton("1.2.3.4")), (1, socket.inet_aton("5.6.7.8"))])
    assert dc._parse_a_records(msg, 7) == {"1.2.3.4", "5.6.7.8"}


def test_nxdomain_parses_as_no_addresses():
    assert dc._parse_a_records(_response(7, [], rcode=3), 7) == set()


@pytest.mark.parametrize("msg_id, rcode", [(8, 0), (7, 2)])
def test_a_wrong_id_or_server_failure_is_not_an_answer(msg_id, rcode):
    assert dc._parse_a_records(_response(msg_id, [], rcode=rcode), 7) is None


def test_encode_name():
    assert dc._encode_name("www.example.com") == b"\x03www\x07example\x03com\x00"
    assert re.fullmatch(rb".+\x00", dc._encode_name("xn--bcher-kva.example"))
