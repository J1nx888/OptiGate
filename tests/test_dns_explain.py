"""dashboard/services/dns_explain.py: Check a name's request, the explain query, the DNS App's answer read back, and
the explanation the API serves. No network: answers come from a fake lookup or from a server on 127.0.0.1."""
from __future__ import annotations

import base64
import re
import socket
import socketserver
import struct
import threading

import pytest

import db
import dns_rules
import tunnel
from dns_contract import build_fixture as contract
from dns_wire import TYPE_TXT, WireName
from filter_lists import FilterListFiles, ListSource, RuleOrigins
from services import dns_explain
from services.dns_explain import DnsExplain, ExplainClient, ExplainLookup, ExplainRequest, ExplainText, RuleFeature
from services.result import ServiceError

VERSION = "1" * 64
QUERY = "ads.example.a.192-168-1-30.explain.optigate-probe.home.arpa"

# The App's answer for 192.168.1.30 and ads.example: list 1's set entry blocks it, and list 2's regex line that also
# matched is overruled.
BLOCKED = [
    b"v=1", b"policy=" + VERSION.encode(), b"name=ads.example", b"qtype=A", b"client=192.168.1.30", b"kind=block",
    b"step=11", b"reason=dns_native_filter_deny", b"list=1",
    b"item=decided", b"list=1", b"version=9", b"entry=ads.example", b"flags=4",
    b"item=overruled", b"list=2", b"version=5", b"line=2", b"text=(?i)ads", b"+%5C.example",
]

LIST_TEXT = "! Household ads\n||ads.example^$important\n@@||ok.ads.example^\n"
SHARED_TEXT = "! Shared\n/ads\\.example/\n"


class FakeLookup:
    """ExplainLookup's shape: these strings, or the OSError stored."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def ask(self, request, client):
        self.asked.append((request.name, request.qtype, client.label))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _device(conn, label="Sam's phone", mac="aa:bb:cc:dd:ee:30", address="192.168.1.30"):
    """A device, with an active binding to `address` unless it is None."""
    device = conn.execute(
        "INSERT INTO devices (mac_address, label, created_at) VALUES (?, ?, ?)", (mac, label, db.now_iso())
    ).lastrowid
    if address:
        conn.execute(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
            "active) VALUES (?, ?, ?, ?, ?, 'active_scan', 1)",
            (device, mac, address, db.now_iso(), db.now_iso()),
        )
    return device


def _lists(conn):
    conn.execute("INSERT INTO filter_lists (id, name, rules_text, created_at) VALUES (1, 'Household ads', ?, ?)",
                 (LIST_TEXT, db.now_iso()))
    conn.execute("INSERT INTO filter_lists (id, name, url, created_at) VALUES (2, 'Shared list', ?, ?)",
                 ("https://lists.example/shared.txt", db.now_iso()))


@pytest.fixture
def dns_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(dns_explain, "DNS_DIR", str(tmp_path))
    return tmp_path


def _explain(conn, answer, **args):
    lookup = FakeLookup(answer)
    return DnsExplain(conn, lookup).view(args), lookup


@pytest.mark.parametrize("args, expected", [
    ({"name": "WWW.Example.COM.", "device": "4"}, ("www.example.com", "A", 4, None)),
    ({"name": "https://Ads.Example/path?x=1", "qtype": "aaaa", "client": "192.168.1.30"},
     ("ads.example", "AAAA", None, "192.168.1.30")),
    ({"name": "bücher.example", "qtype": "https", "client": "UNKNOWN"}, ("xn--bcher-kva.example", "HTTPS", None, "unknown")),
    ({"name": "mail.example", "qtype": "mx", "device": "4"}, ("mail.example", "MX", 4, None)),
    ({"name": "mail.example", "qtype": "TXT", "device": "4"}, ("mail.example", "TXT", 4, None)),
], ids=["device", "pasted address", "international name", "mx", "txt"])
def test_a_request_reads_the_name_the_type_and_who_asks(args, expected):
    request = ExplainRequest.from_args(args)
    assert (request.name, request.qtype, request.device_id, request.client) == expected


@pytest.mark.parametrize("args, code, field", [
    ({}, "dns.explain.name_required", "name"),
    ({"name": "bad..example", "device": "1"}, "dns.explain.bad_name", "name"),
    ({"name": "http://[x/y", "device": "1"}, "dns.explain.bad_name", "name"),
    ({"name": "a" * 64 + ".example", "device": "1"}, "dns.explain.bad_name", "name"),
    ({"name": ("a" * 60 + ".") * 3 + "abcdefghijk.example", "device": "1"}, "dns.explain.name_too_long", "name"),
    ({"name": "ads.example", "device": "1", "qtype": "SRV"}, "dns.explain.bad_qtype", "qtype"),
    ({"name": "ads.example"}, "dns.explain.bad_client", "client"),
    ({"name": "ads.example", "device": "1", "client": "unknown"}, "dns.explain.bad_client", "client"),
    ({"name": "ads.example", "device": "one"}, "dns.explain.bad_client", "client"),
    ({"name": "ads.example", "client": "192.168.1"}, "dns.explain.bad_client", "client"),
], ids=["no name", "empty label", "not an address", "long label", "long name", "type", "no client", "both", "device id", "address"])
def test_a_request_that_cant_be_checked_names_the_field_at_fault(args, code, field):
    with pytest.raises(ServiceError) as error:
        ExplainRequest.from_args(args)
    assert (error.value.code, error.value.field, error.value.status) == (code, field, 400)


def test_a_name_one_character_too_long_is_refused():
    longest = ".".join(["a" * 63] * 4)[:dns_explain.MAX_NAME_LENGTH]

    assert ExplainRequest.from_args({"name": longest, "client": "unknown"}).name == longest
    with pytest.raises(ServiceError) as error:
        ExplainRequest.from_args({"name": longest + "a", "client": "unknown"})
    assert error.value.code == "dns.explain.name_too_long"


def test_the_longest_name_allowed_fits_an_explain_query_for_any_client_and_type():
    name = ".".join(["a" * 63] * 4)[:dns_explain.MAX_NAME_LENGTH]
    query = f"{name}.https.255-255-255-255.{dns_explain.dns_layout.EXPLAIN_ZONE}"

    assert len(name) == dns_explain.MAX_NAME_LENGTH
    assert len(query) <= dns_explain.dns_layout.MAX_NAME_LENGTH
    assert WireName.encode(query)


def test_a_device_is_checked_at_its_address_now_and_an_address_names_its_device(conn):
    device = _device(conn)

    assert ExplainClient.of(conn, ExplainRequest("ads.example", "A", device_id=device)) == ExplainClient(
        "192.168.1.30", device, "Sam's phone")
    assert ExplainClient.of(conn, ExplainRequest("ads.example", "A", client="192.168.1.30")).device_id == device
    assert ExplainClient.of(conn, ExplainRequest("ads.example", "A", client="192.168.1.77")) == ExplainClient(
        "192.168.1.77")
    unknown = ExplainClient.of(conn, ExplainRequest("ads.example", "A", client="unknown"))
    assert (unknown.address, unknown.label) == (None, "unknown")

    with pytest.raises(ServiceError) as gone:
        ExplainClient.of(conn, ExplainRequest("ads.example", "A", device_id=device + 1))
    assert (gone.value.code, gone.value.status) == ("devices.not_found", 404)
    offline = _device(conn, "Old tablet", "aa:bb:cc:dd:ee:31", address="192.168.1.31")
    conn.execute("UPDATE device_bindings SET active = 0 WHERE device_id = ?", (offline,))
    with pytest.raises(ServiceError) as away:
        ExplainClient.of(conn, ExplainRequest("ads.example", "A", device_id=offline))
    assert (away.value.code, away.value.status, away.value.params) == (
        "dns.explain.device_offline", 409, {"name": "Old tablet"})


def test_a_protected_phone_with_no_address_at_home_is_checked_at_its_tunnel_address(conn):
    phone = _device(conn)
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    peer = tunnel.create_peer(conn, phone, base64.b64encode(bytes(32)).decode())
    assert ExplainClient.address_of(conn, phone) == "192.168.1.30", "its address at home comes first"

    conn.execute("UPDATE device_bindings SET active = 0 WHERE device_id = ?", (phone,))
    assert ExplainClient.of(conn, ExplainRequest("ads.example", "A", device_id=phone)) == ExplainClient(
        peer, phone, "Sam's phone")

    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    assert ExplainClient.address_of(conn, phone) is None


def test_an_address_in_the_tunnel_range_is_only_ever_its_peers(conn):
    tablet = _device(conn, "Tablet", "aa:bb:cc:dd:ee:31", address="10.214.0.9")
    assert ExplainClient.address_of(conn, tablet) == "10.214.0.9", "the feature is off"

    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    assert ExplainClient.address_of(conn, tablet) is None


def test_the_answer_reads_back_with_its_continuations_escapes_and_items():
    text = ExplainText.parse([
        b"v=1", b"policy=none", b"kind=local", b"a=192.168.1.60",
        b"item=decided", b"list=1", b"version=9", b"line=2", b"text=(?i)^ads", b"+[0-9]+%25", b"truncated=3",
    ])

    assert text.fields == {"v": "1", "policy": "none", "kind": "local", "a": "192.168.1.60", "truncated": "3"}
    assert text.items == [{"role": "decided", "list": "1", "version": "9", "line": "2", "text": "(?i)^ads[0-9]+%"}]


@pytest.mark.parametrize("strings", [[], [b"v=2"], [b"kind=block"], [b"v=1", b"no key"], [b"v=1", "é".encode()]],
                         ids=["empty", "format 2", "no format", "not key=value", "not ascii"])
def test_strings_that_arent_the_answer_are_refused(strings):
    with pytest.raises(ValueError):
        ExplainText.parse(strings)


@pytest.mark.parametrize("action, kind, value, report, block_page, qtypes, feature", [
    ("deny", "regex", "(?i)^.*$", None, True, None, RuleFeature.QUARANTINE),
    ("deny", "suffix", "crunchyroll.com", "dns_hard_deny", True, None, RuleFeature.DOMAINS),
    ("strip_https", "regex", "(?i)^.*$", None, False, None, RuleFeature.HTTPS_RECORDS),
    ("deny", "exact", "www.youtube.com", None, True, None, RuleFeature.INTEGRATION),
    ("bypass", "exact", "www.youtube-nocookie.com", None, False, "A|AAAA", RuleFeature.INTEGRATION_PLAYER),
    ("bypass", "suffix", "i.ytimg.com", None, False, "A|AAAA", RuleFeature.CATEGORY_SCOPE),
    ("nxdomain", "exact", "use-application-dns.net", None, False, None, RuleFeature.DOH_CANARY),
    ("deny", "suffix", "dns.google", None, False, None, RuleFeature.DOH_PROVIDERS),
    ("bypass", "regex", "(?i)ads", None, False, None, RuleFeature.ALWAYS_ALLOW),
    ("bypass", "exact", "ads.example", None, False, None, RuleFeature.FREED),
])
def test_a_rule_is_named_after_the_feature_its_shape_belongs_to(action, kind, value, report, block_page, qtypes, feature):
    assert RuleFeature.of(action, kind, value, report, block_page, qtypes) == feature


def test_every_rule_source_writes_the_shape_its_feature_is_told_by(conn):
    """controller/dns_rules.py's rule sources over the contract household. Its Report has no blocked names and no
    unticked big category, so NativeFreeRules' and CategoryScopeBypassRules' rules are built the way those sources
    build each of theirs."""
    contract.create_household(conn)
    devices = dns_rules.EligibleDevices.load(conn)
    players = dns_rules.EmbeddedPlayerRules(conn, devices, contract.NOW).rules()
    anti_doh = dns_rules.AntiDohRules().rules()
    sources = {
        RuleFeature.QUARANTINE: dns_rules.HeldDeviceRules(conn, contract.BLOCK_PAGE_IP).rules(),
        RuleFeature.DOMAINS: [
            *dns_rules.DomainDenyRules(conn, devices, "bump").rules(),
            *dns_rules.DomainDenyRules(conn, devices, "splice").rules(),
        ],
        RuleFeature.HTTPS_RECORDS: dns_rules.EchStripRules(devices).rules(),
        RuleFeature.INTEGRATION: [rule for rule in players if rule.action == "deny"],
        RuleFeature.INTEGRATION_PLAYER: [rule for rule in players if rule.action == "bypass"],
        RuleFeature.CATEGORY_SCOPE: [dns_rules.PolicyRule(
            "bypass", dns_rules.Match.for_pattern(re.escape("i.ytimg.com")), ("192.168.1.10",), qtypes=("A", "AAAA"),
        )],
        RuleFeature.DOH_CANARY: [rule for rule in anti_doh if rule.action == "nxdomain"],
        RuleFeature.DOH_PROVIDERS: [rule for rule in anti_doh if rule.action == "deny"],
        RuleFeature.ALWAYS_ALLOW: dns_rules.AlwaysAllowRules(conn, devices).rules(),
        RuleFeature.FREED: [dns_rules.PolicyRule("bypass", dns_rules.Match.for_hosts(("ads.example",)), None)],
    }

    for feature, rules in sources.items():
        assert rules, feature
        for rule in rules:
            qtypes = "|".join(rule.qtypes) if rule.qtypes else None
            value = rule.match.values[0]
            assert RuleFeature.of(rule.action, rule.match.kind, value, rule.report, rule.block_page, qtypes) == feature, rule


class _Answers(socketserver.BaseRequestHandler):
    """A DNS server on 127.0.0.1 over TCP: records each question's name and answers with server.reply(query_id)."""

    def handle(self):
        length = struct.unpack("!H", self.request.recv(2))[0]
        query = self.request.recv(length)
        name, position = [], 12
        while query[position]:
            name.append(query[position + 1:position + 1 + query[position]].decode())
            position += 1 + query[position]
        self.server.asked.append(".".join(name))
        reply = self.server.reply(struct.unpack("!H", query[:2])[0])
        self.request.sendall(struct.pack("!H", len(reply)) + reply)


def _reply(strings, rcode=0, records=1):
    """A response with `records` TXT records holding `strings` (none when there are no strings)."""
    def reply(query_id):
        data = b"".join(bytes([len(text)]) + text for text in strings)
        count = records if strings else 0
        message = struct.pack("!HHHHHH", query_id, 0x8580 | rcode, 1, count, 0, 0)
        message += WireName.encode(QUERY) + struct.pack("!HH", TYPE_TXT, 1)
        for _ in range(count):
            message += b"\xc0\x0c" + struct.pack("!HHIH", TYPE_TXT, 1, 0, len(data)) + data
        return message
    return reply


@pytest.fixture
def dns_server():
    server = socketserver.TCPServer(("127.0.0.1", 0), _Answers)
    server.asked = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_the_lookup_asks_the_explain_name_over_tcp_and_reads_the_txt_strings(dns_server):
    lookup = ExplainLookup(dns_server.server_address[1])
    request, client = ExplainRequest("ads.example", "A", client="192.168.1.30"), ExplainClient("192.168.1.30")

    dns_server.reply = _reply([b"v=1", b"kind=block"])
    assert lookup.ask(request, client) == [b"v=1", b"kind=block"]
    dns_server.reply = _reply([], rcode=3)
    assert lookup.ask(request, client) is None
    assert dns_server.asked == [QUERY, QUERY]


@pytest.mark.parametrize("reply", [_reply([b"v=1"], rcode=2), _reply([b"v=1"], records=2)],
                         ids=["server failure", "two records"])
def test_an_answer_that_isnt_one_txt_record_in_a_noerror_response_is_none(dns_server, reply):
    dns_server.reply = reply

    assert ExplainLookup(dns_server.server_address[1]).ask(
        ExplainRequest("ads.example", "A", client="unknown"), ExplainClient(None)) is None


def test_a_dns_server_that_doesnt_listen_is_an_os_error():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(OSError):
        ExplainLookup(port, timeout=1.0).ask(ExplainRequest("ads.example", "A", client="unknown"), ExplainClient(None))


@pytest.mark.parametrize("value, port", [("5399", 5399), ("", 5356), ("70000", 5356), ("dns", 5356)],
                         ids=["set", "unset", "not a port", "not a number"])
def test_the_lookup_asks_technitiums_dns_port(monkeypatch, value, port):
    monkeypatch.setenv("DNS_PORT", value)

    assert ExplainLookup.from_env()._port == port


def test_the_explanation_names_the_list_and_shows_the_lines_its_rules_came_from(conn, dns_dir):
    _lists(conn)
    device = _device(conn)
    files = FilterListFiles(str(dns_dir))
    files.write_source(1, 9, ListSource(LIST_TEXT, RuleOrigins(entries=(("ads.example", 4, (2,)),))))
    files.write_source(2, 5, ListSource(SHARED_TEXT, RuleOrigins(rules=(2,))))

    view, lookup = _explain(conn, BLOCKED, name="ads.example", device=str(device))

    assert lookup.asked == [("ads.example", "A", "192-168-1-30")]
    assert view["client"] == {"ip": "192.168.1.30", "unknown": False, "device_id": device, "device_name": "Sam's phone"}
    assert view["policy_version"] == VERSION
    assert view["decision"] == {
        "kind": "block", "step": 11, "reason": "dns_native_filter_deny", "block_page": False, "category": None,
        "list": {"id": 1, "name": "Household ads"}, "address": None, "target": None, "records": [],
    }
    decided, overruled = view["items"]
    assert decided == {
        "role": "decided", "source": "list_entry", "list": {"id": 1, "name": "Household ads"}, "version": 9,
        "entry": "ads.example", "flags": {"exact": False, "allow": False, "important": True, "badfilter": False},
        "lines": [{"number": 2, "text": "||ads.example^$important"}], "lines_status": "found",
    }
    assert (overruled["source"], overruled["list"], overruled["line"], overruled["text"], overruled["options"]) == (
        "list_line", {"id": 2, "name": "Shared list"}, 2, "(?i)ads\\.example", [])
    assert overruled["lines"] == [{"number": 2, "text": "/ads\\.example/"}]


@pytest.mark.parametrize("text, shown, options", [
    ("B\tS\tnas.example\tclient=person:3\trewrite=NOERROR;A;192.168.1.60", "nas.example", ["client", "rewrite"]),
    ("A\tE\tok.example\tdnstype=28", "ok.example", ["dnstype"]),
    ("B\tR\t(?i)ads\\.example\tbadfilter", "(?i)ads\\.example", ["badfilter"]),
    ("B\tS\tnot a rule line", "B\tS\tnot a rule line", []),
], ids=["rewrite_for_a_person", "exception_for_aaaa", "cancelling_regex", "not_a_rules_line"])
def test_a_list_rule_with_options_names_its_value_and_options(conn, dns_dir, text, shown, options):
    _lists(conn)
    answer = [b"v=1", b"policy=" + VERSION.encode(), b"kind=allow", b"step=13",
              b"item=out_of_scope", b"list=2", b"version=5", b"line=2", b"text=" + text.encode()]

    view, _lookup = _explain(conn, answer, name="nas.example", client="192.168.1.30")

    [item] = view["items"]
    assert (item["source"], item["text"], item["options"]) == ("list_line", shown, options)


def test_a_list_rule_without_options_keeps_its_text(conn, dns_dir):
    _lists(conn)
    answer = [b"v=1", b"policy=" + VERSION.encode(), b"kind=allow", b"step=13",
              b"item=also", b"list=2", b"version=5", b"line=2", b"text=(?i)^ads\\.example$"]

    view, _lookup = _explain(conn, answer, name="ads.example", client="192.168.1.30")

    [item] = view["items"]
    assert (item["text"], item["options"]) == ("(?i)^ads\\.example$", [])


def test_a_list_updated_since_or_without_its_text_says_so(conn, dns_dir):
    _lists(conn)
    view, _lookup = _explain(conn, BLOCKED, name="ads.example", client="192.168.1.30")
    assert [item["lines_status"] for item in view["items"]] == ["unavailable", "unavailable"]

    FilterListFiles(str(dns_dir)).write_source(1, 8, ListSource(LIST_TEXT, RuleOrigins()))
    view, _lookup = _explain(conn, BLOCKED, name="ads.example", client="192.168.1.30")
    assert [(item["lines_status"], item["lines"]) for item in view["items"]] == [("changed", []), ("unavailable", [])]


def test_rules_categories_local_names_and_safesearch_are_named(conn, dns_dir):
    category = conn.execute("INSERT INTO categories (name, created_at) VALUES ('Social', ?)", (db.now_iso(),)).lastrowid
    answer = [
        b"v=1", b"policy=none", b"kind=block", b"step=6", b"reason=dns_category_deny", b"category=%d" % category,
        b"item=decided", b"category=%d" % category, b"entry=tiktok.com",
        b"item=lifted", b"rule=3", b"action=bypass", b"match=exact:www.youtube-nocookie.com", b"qtypes=A|AAAA",
        b"item=also", b"local=*.lab.home",
        b"item=safesearch_off", b"engine=google", b"host=www.google.com", b"truncated=2",
    ]

    view, _lookup = _explain(conn, answer, name="tiktok.com", client="unknown")

    assert view["decision"]["category"] == {"id": category, "name": "Social"}
    assert view["items"] == [
        {"role": "decided", "source": "category", "category": {"id": category, "name": "Social"}, "entry": "tiktok.com",
         "regex": False},
        {"role": "lifted", "source": "rule", "rule": 3, "action": "bypass", "feature": RuleFeature.INTEGRATION_PLAYER,
         "match": {"kind": "exact", "value": "www.youtube-nocookie.com"}, "report": None, "block_page": False,
         "qtypes": ["A", "AAAA"]},
        {"role": "also", "source": "local_name", "entry": "*.lab.home"},
        {"role": "safesearch_off", "source": "safesearch", "engine": "google", "host": "www.google.com"},
    ]
    assert (view["policy_version"], view["truncated"], view["client"]["unknown"]) == (None, 2, True)


@pytest.mark.parametrize("answer, code", [
    (OSError("refused"), "dns.explain.unreachable"),
    (None, "dns.explain.not_answered"),
    ([b"v=9"], "dns.explain.not_answered"),
    ([b"v=1", b"error=failed"], "dns.explain.failed"),
], ids=["unreachable", "no answer", "other format", "failed"])
def test_a_dns_server_or_app_that_doesnt_explain_is_a_503(conn, dns_dir, answer, code):
    with pytest.raises(ServiceError) as error:
        _explain(conn, answer, name="ads.example", client="unknown")
    assert (error.value.code, error.value.status) == (code, 503)


def _answer(*strings: str) -> list[bytes]:
    head = ["v=1", f"policy={VERSION}", "name=x.example", "qtype=A", "client=192.168.1.30"]
    return [text.encode() for text in head + list(strings)]


def test_cancelled_turned_off_and_out_of_scope_items_name_their_list(conn, dns_dir):
    _lists(conn)
    answer = _answer(
        "kind=allow", "step=13",
        "item=cancelled", "list=1", "version=9", "entry=x.example", "flags=0", "by=2",
        "item=turned_off", "list=1", "version=9", "line=3", "text=B%09S%09x.example%09rewrite=NOERROR;A;192.168.1.60", "by=2",
        "item=out_of_scope", "list=2", "version=5", "line=4", "text=B%09S%09x.example%09rewrite=NOERROR;A;203.0.113.50",
    )

    view, _lookup = _explain(conn, answer, name="x.example", client="192.168.1.30")

    assert [(item["role"], item["list"]["name"], item.get("by_list")) for item in view["items"]] == [
        ("cancelled", "Household ads", {"id": 2, "name": "Shared list"}),
        ("turned_off", "Household ads", {"id": 2, "name": "Shared list"}),
        ("out_of_scope", "Shared list", None),
    ]


def test_a_rewrite_decision_carries_its_records(conn, dns_dir):
    _lists(conn)
    answer = _answer("kind=rewrite", "step=11", "reason=dns_filter_rewrite", "list=1",
                     "record=A%20192.168.1.60", "record=A%20192.168.1.61")

    view, _lookup = _explain(conn, answer, name="x.example", client="192.168.1.30")

    assert (view["decision"]["kind"], view["decision"]["list"], view["decision"]["records"]) == (
        "rewrite", {"id": 1, "name": "Household ads"}, ["A 192.168.1.60", "A 192.168.1.61"])


def test_a_badfilter_entry_shows_its_flag(conn, dns_dir):
    _lists(conn)
    answer = _answer("kind=allow", "step=13", "item=exception", "list=2", "version=5", "entry=x.example", "flags=8")

    view, _lookup = _explain(conn, answer, name="x.example", client="192.168.1.30")

    assert view["items"][0]["flags"] == {"exact": False, "allow": False, "important": False, "badfilter": True}
