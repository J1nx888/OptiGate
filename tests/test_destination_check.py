"""common/destination_check.py: plain HTTP must really go to the site its
Host header names (internal #68). No network: the resolvers are injected, and the
DNS parser is fed hand-built responses."""
from __future__ import annotations

import socket
import struct
from pathlib import Path

import pytest

import destination_check as dc
import dns_layout
from dns_wire import WireName

SQUID_CONF = Path(__file__).resolve().parent.parent / "proxy" / "squid.conf.template"
ENTRYPOINT = Path(__file__).resolve().parent.parent / "proxy" / "entrypoint.sh"


class FakeResolver:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, name):
        self.calls += 1
        return self.answers.pop(0) if self.answers else None


@pytest.fixture
def checker():
    return dc.DestinationCheck(dc.SeenAddresses())


@pytest.fixture
def asked(monkeypatch):
    """Every DnsLookup asked, by address, answering nothing."""
    addresses = []
    monkeypatch.setattr(dc.DnsLookup, "__call__", lambda self, name: addresses.append(self.address))
    return addresses


def test_squid_asks_what_the_check_asks():
    """Squid's forgery check and the address check must see the same answer the device got."""
    lines = SQUID_CONF.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("dns_nameservers")] == ["dns_nameservers 127.0.0.153"]
    assert not [line for line in lines if line.startswith("include") and "dns.conf" in line]
    assert dc.BOX_RESOLVER == dns_layout.BOX_RESOLVER == ("127.0.0.153", dns_layout.PLAIN_DNS_PORT)


def test_the_check_asks_only_technitiums_box_listener(checker, asked):
    assert dc.LOOKUPS == (dc.DnsLookup("127.0.0.153", dns_layout.PLAIN_DNS_PORT),)
    assert checker.check("example.com", "93.184.215.14", dc.LOOKUPS) == dc.UNVERIFIED
    assert asked == [dc.BOX_RESOLVER]


def test_the_entrypoint_writes_no_dns_conf():
    entrypoint = ENTRYPOINT.read_text(encoding="utf-8")
    assert "dns.conf" not in entrypoint and "dns_conf_watch" not in entrypoint


def test_quad9_asks_its_two_addresses_in_turn(asked):
    assert dc.QUAD9("example.com") is None
    assert asked == [("9.9.9.10", 53), ("149.112.112.10", 53)]


def test_quad9_stops_at_the_first_answer():
    first, second = FakeResolver({"93.184.215.14"}), FakeResolver({"45.33.32.156"})
    assert dc.FirstAnswer((first, second))("example.com") == {"93.184.215.14"}
    assert second.calls == 0


def test_quad9_saying_a_name_does_not_exist_is_an_answer():
    first, second = FakeResolver(set()), FakeResolver({"45.33.32.156"})
    assert dc.FirstAnswer((first, second))("no-such.example") == set()
    assert second.calls == 0


def test_destination_among_the_hosts_addresses_is_ok(checker):
    fallback = FakeResolver()
    assert checker.check("example.com", "93.184.215.14", (FakeResolver({"93.184.215.14"}), fallback)) == dc.OK
    assert fallback.calls == 0  # the second resolver only asked on a miss


def test_destination_not_among_them_is_a_mismatch(checker):
    fallback = FakeResolver({"93.184.215.14"})
    assert checker.check("example.com", "45.33.32.156", (FakeResolver({"93.184.215.14"}), fallback)) == dc.MISMATCH
    assert fallback.calls == 1  # asked the second resolver before calling it a mismatch


def test_a_rotating_pool_is_caught_by_the_second_resolvers_answer(checker):
    """The first resolver handed out another address of the pool; the
    second one's cache has the one the device got."""
    resolvers = (FakeResolver({"172.253.115.94"}), FakeResolver({"64.233.180.94"}))
    assert checker.check("connectivitycheck.gstatic.com", "64.233.180.94", resolvers) == dc.OK


def test_one_resolver_is_asked_once(checker):
    """Technitium's mode: its box listener is the cache the device filled,
    so a miss there is a mismatch."""
    box = FakeResolver({"172.253.115.94"})
    assert checker.check("connectivitycheck.gstatic.com", "64.233.180.94", (box,)) == dc.MISMATCH
    assert box.calls == 1


def test_addresses_seen_earlier_are_remembered(checker):
    checker.check("cdn.example", "8.8.4.4", (FakeResolver({"8.8.4.4"}), FakeResolver()))
    resolver, fallback = FakeResolver(), FakeResolver()
    assert checker.check("cdn.example", "8.8.4.4", (resolver, fallback)) == dc.OK
    assert resolver.calls == fallback.calls == 0


def test_every_address_seen_counts_later(checker):
    checker.check("cdn.example", "8.8.4.4", (FakeResolver({"1.1.1.1"}), FakeResolver({"8.8.4.4"})))
    assert checker.check("cdn.example", "1.1.1.1", (FakeResolver(), FakeResolver())) == dc.OK


def test_remembered_addresses_expire():
    now = [1000.0]
    checker = dc.DestinationCheck(dc.SeenAddresses(), clock=lambda: now[0])
    checker.check("cdn.example", "8.8.4.4", (FakeResolver({"8.8.4.4"}), FakeResolver()))
    now[0] += dc.REMEMBER_SECONDS + 1
    assert checker.check("cdn.example", "8.8.4.4", (FakeResolver({"1.1.1.1"}), FakeResolver({"1.1.1.1"}))) \
        == dc.MISMATCH


def test_each_check_has_its_own_memory():
    dc.DestinationCheck(dc.SeenAddresses()).check("cdn.example", "8.8.4.4", (FakeResolver({"8.8.4.4"}),))
    assert dc.DestinationCheck(dc.SeenAddresses()).check("cdn.example", "8.8.4.4", (FakeResolver(),)) \
        == dc.UNVERIFIED


def test_no_answer_at_all_is_unverified(checker):
    assert checker.check("example.com", "93.184.215.14", (FakeResolver(None), FakeResolver(None))) == dc.UNVERIFIED


def test_one_answering_resolver_is_enough(checker):
    assert checker.check("example.com", "93.184.215.14", (FakeResolver(None), FakeResolver({"93.184.215.14"}))) \
        == dc.OK
    assert checker.check("example.org", "45.33.32.156", (FakeResolver({"93.184.215.14"}), FakeResolver(None))) \
        == dc.MISMATCH


def test_nxdomain_is_a_mismatch(checker):
    assert checker.check("no-such.example", "93.184.215.14", (FakeResolver(set()), FakeResolver(set()))) \
        == dc.MISMATCH


@pytest.mark.parametrize("destination", ["192.168.1.1", "10.0.0.5", "172.16.3.4", "127.0.0.1", "169.254.1.1",
                                         "100.64.0.1", "2001:db8::1"])
def test_local_and_ipv6_destinations_are_exempt(checker, destination):
    resolver = FakeResolver()
    assert checker.check("printer.local", destination, (resolver, resolver)) == dc.OK
    assert resolver.calls == 0


@pytest.mark.parametrize("host, verdict", [("93.184.215.14", dc.OK), ("45.33.32.156", dc.MISMATCH)])
def test_an_ip_address_host_must_be_the_destination(checker, host, verdict):
    assert checker.check(host, "93.184.215.14", (FakeResolver(), FakeResolver())) == verdict


def test_host_is_normalised(checker):
    assert checker.check("Example.COM.", "93.184.215.14", (FakeResolver({"93.184.215.14"}), FakeResolver())) == dc.OK


@pytest.mark.parametrize("host", ["", "a" * 64 + ".example", "bad..example"])
def test_a_host_that_is_not_a_dns_name_is_a_mismatch(checker, host):
    assert checker.check(host, "93.184.215.14", dc.LOOKUPS) == dc.MISMATCH


def test_a_garbled_destination_is_unverified(checker):
    assert checker.check("example.com", "not-an-ip", (FakeResolver(), FakeResolver())) == dc.UNVERIFIED


# ---- DNS wire format ----

def _response(query_id, answers, rcode=0, question="www.example.com"):
    qname = WireName.encode(question)
    msg = struct.pack("!HHHHHH", query_id, 0x8180 | rcode, 1, len(answers), 0, 0) + qname + struct.pack("!HH", 1, 1)
    for rtype, rdata in answers:
        msg += b"\xc0\x0c" + struct.pack("!HHIH", rtype, 1, 300, len(rdata)) + rdata
    return msg


def test_the_query_packet_asks_one_recursive_a_question():
    packet = dc.ARecordQuery("www.example.com", query_id=7).packet
    assert packet == struct.pack("!HHHHHH", 7, 0x0100, 1, 0, 0, 0) + b"\x03www\x07example\x03com\x00" \
        + struct.pack("!HH", 1, 1)


def test_parses_a_records_after_a_cname():
    cname = WireName.encode("edge.example.net")
    msg = _response(7, [(5, cname), (1, socket.inet_aton("1.2.3.4")), (1, socket.inet_aton("5.6.7.8"))])
    assert dc.ARecordQuery("www.example.com", query_id=7).answer(msg) == {"1.2.3.4", "5.6.7.8"}


def test_nxdomain_parses_as_no_addresses():
    msg = _response(7, [(1, socket.inet_aton("1.2.3.4"))], rcode=3)
    assert dc.ARecordQuery("www.example.com", query_id=7).answer(msg) == set()


@pytest.mark.parametrize("msg_id, rcode", [(8, 0), (7, 2)])
def test_a_wrong_id_or_server_failure_is_not_an_answer(msg_id, rcode):
    assert dc.ARecordQuery("www.example.com", query_id=7).answer(_response(msg_id, [], rcode=rcode)) is None


def test_a_query_is_not_its_own_answer():
    query = dc.ARecordQuery("www.example.com", query_id=7)
    assert query.answer(query.packet) is None
