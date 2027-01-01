"""common/filterlist_parser.py: the DNS-applicable subset of adblock syntax, with AdGuard Home's meaning
(cases from the shapes of the AdGuard DNS filter and uBlock Origin's lists)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from filterlist_parser import EVERY_NAME, SKIP_REASONS, Diagnostic, FilterListParser, FilterRule, Modifiers

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("line, rule", [
    ("||caspervisiveogor.cyou^", FilterRule(False, "suffix", "caspervisiveogor.cyou", False)),
    ("||adsrvmedia.adk2.co^$important", FilterRule(False, "suffix", "adsrvmedia.adk2.co", True)),
    ("||direct-specific.com", FilterRule(False, "suffix", "direct-specific.com", False)),
    ("||Upper.Example^", FilterRule(False, "suffix", "upper.example", False)),
    ("@@||example.org^", FilterRule(True, "suffix", "example.org", False)),
    ("@@||example.org^$important", FilterRule(True, "suffix", "example.org", True)),
    ("|exact.example^", FilterRule(False, "exact", "exact.example", False)),
    ("plain.example", FilterRule(False, "exact", "plain.example", False)),
    ("||1.2.3.4^", FilterRule(False, "ip", "1.2.3.4", False)),
    ("||[203.0.113.7]^", FilterRule(False, "ip", "203.0.113.7", False)),  # written as the plain address
    ("||2001:DB8::7^", FilterRule(False, "ip", "2001:db8::7", False)),    # IPv6, compressed and lower case
    ("||[2001:db8:0:0::7]^", FilterRule(False, "ip", "2001:db8::7", False)),
    (r"/^88\.208\.22\.[1234]$/", FilterRule(False, "regex", r"(?i)^88\.208\.22\.[1234]$", False)),
])
def test_one_rule_line_becomes_one_rule(line, rule):
    parsed = FilterListParser().parse(line)

    assert (parsed.rules, parsed.skipped) == ([rule], 0)


def test_a_wildcard_host_becomes_a_regex_for_that_label_text_and_its_subdomains():
    [rule] = FilterListParser().parse("||st-n.ads*-adnow.com^").rules

    assert (rule.allow, rule.match, rule.important) == (False, "regex", False)
    assert re.search(rule.value, "st-n.ads7-adnow.com")
    assert re.search(rule.value, "x.st-n.ads7-adnow.com")
    assert not re.search(rule.value, "st-n.ads7-adnow.com.evil")


def test_a_leading_dot_rule_matches_subdomains_only():
    [rule] = FilterListParser().parse(".bbelements.com^").rules

    assert rule.match == "regex"
    assert re.search(rule.value, "a.bbelements.com")
    assert not re.search(rule.value, "bbelements.com")


@pytest.mark.parametrize("line", [
    "||fxhpaoxqyajvmdg.",                # a prefix match: no DNS equivalent
    "||example.org^$third-party",        # a browser-only modifier
    "||a.example^$ctag=device_phone",    # a DNS-only modifier OptiGate doesn't apply
    "||example.org/ads/banner.js",       # a URL path
    "fe80::1%eth0 nas.example",          # a hosts line with an address no other device can reach
    "/a(/",                              # a regex Python can't compile
])
def test_a_rule_a_dns_server_cannot_apply_is_skipped_and_counted(line):
    parsed = FilterListParser().parse(line)

    assert (parsed.rules, parsed.skipped) == ([], 1)


@pytest.mark.parametrize("line", [
    "! Title: AdGuard DNS filter", "# a comment", "[Adblock Plus 2.0]", "127.0.0.1 localhost",
    "!#if env_mobile", "!#endif", "## Title ##", "##########",
])
def test_comments_directives_and_hosts_file_noise_are_ignored_without_counting(line):
    parsed = FilterListParser().parse(line)

    assert (parsed.rules, parsed.skipped, parsed.excluded) == ([], 0, 0)


@pytest.mark.parametrize("comment", ["# c.example", "## c.example", "#c.example"])
def test_a_hosts_line_blocks_each_of_its_names_exactly_until_an_inline_comment(comment):
    parsed = FilterListParser().parse(f"0.0.0.0 a.example b.example {comment}")

    assert (parsed.rules, parsed.skipped) == (
        [FilterRule(False, "exact", "a.example", False), FilterRule(False, "exact", "b.example", False)], 0)


def test_badfilter_removes_the_rule_it_names_in_the_same_list_and_stays_for_the_others():
    parsed = FilterListParser().parse("||tn.porngo.xxx^\n||tn.porngo.xxx^$badfilter\n||other.example^")

    assert (parsed.rules, parsed.skipped) == ([
        FilterRule(False, "suffix", "other.example", False),
        FilterRule(False, "suffix", "tn.porngo.xxx", False, modifiers=Modifiers(badfilter=True)),
    ], 0)


def test_an_exception_list_turns_every_rule_into_an_exception():
    assert FilterListParser(allowlist=True).parse("||ads.example^$important\n0.0.0.0 b.example").rules == [
        FilterRule(True, "suffix", "ads.example", True), FilterRule(True, "exact", "b.example", False),
    ]


def test_each_rule_knows_its_line_and_the_line_takes_no_part_in_equality():
    rules = FilterListParser(allowlist=True).parse("! comment\n||ads.example^\n\n0.0.0.0 a.example b.example").rules

    assert [rule.line for rule in rules] == [2, 4, 4]
    assert rules[0] == FilterRule(True, "suffix", "ads.example", False)


@pytest.mark.parametrize("line, rules", [
    ("||phish.example^$doc", [FilterRule(False, "suffix", "phish.example", False)]),
    ("||phish.example^$document", [FilterRule(False, "suffix", "phish.example", False)]),
    ("||phish.example^$all", [FilterRule(False, "suffix", "phish.example", False)]),
    ("@@||ok.phish.example^$doc", [FilterRule(True, "suffix", "ok.phish.example", False)]),
    ("||phish.example^$doc,popup", [FilterRule(False, "suffix", "phish.example", False)]),
    ("||phish.example^$all,important", [FilterRule(False, "suffix", "phish.example", True)]),
    ("||phish.example^$doc,reason=malicious", [FilterRule(False, "suffix", "phish.example", False)]),
    ('||phish.example^$all,reason="Not the official site, see https://real.example/"',
     [FilterRule(False, "suffix", "phish.example", False)]),
    ("||phish.example^$doc,reason=Not the official site: https://real.example",
     [FilterRule(False, "suffix", "phish.example", False)]),
    ("||phish.example^$doc,match-case,_,___", [FilterRule(False, "suffix", "phish.example", False)]),
    ("*$doc,to=a.example|b.example",
     [FilterRule(False, "suffix", "a.example", False), FilterRule(False, "suffix", "b.example", False)]),
    ("||shop.$all,to=shop.example|shop.test",
     [FilterRule(False, "suffix", "shop.example", False), FilterRule(False, "suffix", "shop.test", False)]),
])
def test_ublock_origin_whole_page_options_block_the_whole_name(line, rules):
    parsed = FilterListParser().parse(line)

    assert (parsed.rules, parsed.skipped) == (rules, 0)


@pytest.mark.parametrize("line, reason", [
    ("example.com##.ad", "cosmetic"),
    ("###ad-banner", "cosmetic"),
    ("example.com#@#.ad", "cosmetic"),
    ("example.com##+js(set, ads, false)", "cosmetic"),
    ("example.com$$script[data-src]", "cosmetic"),
    ("@@||example.com^$generichide", "cosmetic"),
    ("||example.org/ads/banner.js", "url_path"),
    ("||fxhpaoxqyajvmdg.", "url_path"),
    ("||claim-prize-", "url_path"),
    (r"/^https:\/\/[a-z]{8}\.example\/ads/", "url_path"),
    ("*$doc", "url_path"),
    (".com/c/*?s1=$doc,to=com", "url_path"),
    ("||example.org^$third-party", "page_context"),
    ("||example.org^$domain=a.example", "page_context"),
    ("||example.org^$1p", "page_context"),
    ("||example.org^$script", "resource_type"),
    ("||example.org^$~doc", "resource_type"),
    ("||example.org^$popup", "resource_type"),
    ("||example.org^$redirect=noopjs", "response_modifier"),
    ("||example.org^$removeparam=utm_source", "response_modifier"),
    ("||example.org^$csp=script-src 'none'", "response_modifier"),
    ("||example.org^$ctag=device_phone", "client_tag"),
    ("@@||example.org^$cname", "cname_scope"),
    ("||example.org^$frobnicate", "unknown_modifier"),
    ("/a(/", "bad_regex"),
    ("/" + "(" * 2000 + "a" + ")" * 2000 + "/", "bad_regex"),  # nested deeper than Python reads
    ("/a{99999999999}/", "bad_regex"),                         # a count past Python's largest
    (r"/^ad(?!min)[a-z]+\.example$/", "engine_regex"),
    ("!#include more.txt", "include_local"),
    ("||a.example^$dnstype=BOGUS", "bad_modifier"),
    ("||a.example^$dnsrewrite=NOERROR;HTTPS;1 . alpn=h2", "bad_modifier"),  # a record type it can't answer with
    ("||a.example^$empty,dnsrewrite=203.0.113.7", "bad_modifier"),
    ("||a.example^$ipaddress=192.168.*", "bad_modifier"),
    ("||a.example^$ipaddress=lan,dnsrewrite=203.0.113.7", "bad_modifier"),
    ("||a.example^$client=~", "bad_modifier"),
    ("||a.example^$client='my phone", "bad_modifier"),       # an unclosed quote
    ("||a.example^$dnstype=A,dnstype=AAAA", "bad_modifier"),
    ("||a.example^$~dnstype=A", "bad_modifier"),
    ("||shop.*^$doc,to=shop.*", "bad_modifier"),
    ("||a.example^$all,to=example", "bad_modifier"),
    ("*$doc,to=com", "bad_modifier"),                        # never a whole top-level domain
    ("*$doc,to=a.example|zip", "bad_modifier"),
    ("||a.example^$client=nobody", "unknown_client"),
    ("||a.example^$client=~nobody", "unknown_client"),
    ("||a.example^$client=::1.2.3.0/120", "unknown_client"),  # the DNS App writes this network another way
    ("||a.example^$client=fe80::5efe:1.2.3.4", "unknown_client"),
])
def test_each_line_the_dns_server_cannot_apply_is_counted_under_its_reason(line, reason):
    parsed = FilterListParser().parse(line)

    assert (parsed.rules, parsed.skipped_by) == ([], {reason: 1})
    assert reason in SKIP_REASONS


@pytest.mark.parametrize("line, reason", [
    ("||example.org/ads.js$script,domain=a.example", "url_path"),
    ("||example.org^$script,domain=a.example", "page_context"),
    ("||example.org^$third-party,client=192.168.1.10", "page_context"),
    ("||example.org^$frobnicate,dnstype=AAAA", "unknown_modifier"),
])
def test_a_line_with_several_reasons_counts_under_the_first_in_order(line, reason):
    assert FilterListParser().parse(line).skipped_by == {reason: 1}


def test_a_badfilter_naming_a_rule_this_list_lacks_stays_for_the_other_lists():
    parsed = FilterListParser().parse("||kept.example^\n||elsewhere.example^$badfilter")

    assert (parsed.rules, parsed.skipped_by) == ([
        FilterRule(False, "suffix", "kept.example", False),
        FilterRule(False, "suffix", "elsewhere.example", False, modifiers=Modifiers(badfilter=True)),
    ], {})


def test_diagnostics_list_each_skipped_and_excluded_line_by_number():
    text = "\n".join([
        "! a comment",
        "||ads.example^",
        "example.com##.ad",
        "!#if env_mobile",
        "||mobile.example^",
        "!#endif",
        "||gone.example^$badfilter",
    ])

    parsed = FilterListParser(excluded={5}, diagnostics=True).parse(text)

    assert [rule.value for rule in parsed.rules] == ["ads.example", "gone.example"]
    assert (parsed.skipped_by, parsed.skipped, parsed.excluded) == ({"cosmetic": 1}, 1, 1)
    assert parsed.diagnostics == [
        Diagnostic(3, "example.com##.ad", "cosmetic"),
        Diagnostic(5, "||mobile.example^", "excluded"),
    ]


def test_without_diagnostics_the_lines_are_only_counted():
    assert FilterListParser().parse("example.com##.ad").diagnostics == []


def test_the_card_labels_every_skip_reason_and_lists_them_in_the_parsers_order():
    labels = json.loads((REPO / "spa/src/i18n/locales/en/settings.json").read_text(encoding="utf-8"))
    endpoint = (REPO / "spa/src/api/endpoints/filterLists.ts").read_text(encoding="utf-8")
    listed = re.search(r"SKIP_REASONS = \[(.*?)\] as const", endpoint, re.DOTALL)

    assert set(labels["filter_lists"]["skip_reasons"]) == set(SKIP_REASONS)
    assert tuple(re.findall(r"'(\w+)'", listed.group(1))) == SKIP_REASONS


class _Household:
    """A directory with one device, one person and one group."""

    def refs(self, name: str) -> tuple[str, ...]:
        return {
            "kids tablet": ("device:4",), "sam": ("device:2", "device:3"), "person:alex": ("person:1",),
            "group:tvs": ("group:1",),
        }.get(name.strip().lower(), ())


@pytest.mark.parametrize("line, match, value, fields", [
    ("||a.example^$dnstype=AAAA", "suffix", "a.example", (("dnstype", "28"),)),
    ("||a.example^$dnstype=aaaa|A|TYPE64", "suffix", "a.example", (("dnstype", "1|28|64"),)),
    ("||a.example^$dnstype=~HTTPS|~TXT", "suffix", "a.example", (("dnstype", "~16|~65"),)),
    ("||a.example^$dnstype=~A|AAAA", "suffix", "a.example", (("dnstype", "28"),)),  # a listed type wins
    ("||a.example^$denyallow=z.a.example|b.a.example", "suffix", "a.example", (("denyallow", "b.a.example|z.a.example"),)),
    ("*$denyallow=example.com", "regex", EVERY_NAME, (("denyallow", "example.com"),)),
    ("*$doc,to=a.example|~b.a.example", "suffix", "a.example", (("denyallow", "b.a.example"),)),
    ("||x.example^$to=ads.x.example", "suffix", "x.example", (("to", "ads.x.example"),)),
    ("||a.example^$client=192.168.1.30", "suffix", "a.example", (("client", "192.168.1.30"),)),
    ("||a.example^$client=192.168.1.5/24", "suffix", "a.example", (("client", "192.168.1.0/24"),)),
    ("||a.example^$client=2001:db8::5/32", "suffix", "a.example", (("client", "2001:db8::/32"),)),
    ("||a.example^$client=::/0", "suffix", "a.example", (("client", "::/0"),)),
    ("||a.example^$client=~'Kids Tablet'|person:Alex", "suffix", "a.example", (("client", "person:1|~device:4"),)),
    ("||a.example^$client=Sam", "suffix", "a.example", (("client", "device:2|device:3"),)),
    ("||a.example^$client=group:TVs,dnstype=A", "suffix", "a.example", (("dnstype", "1"), ("client", "group:1"))),
    ("||a.example^$ipaddress=LAN", "suffix", "a.example", (("ipaddress", "lan"),)),
    ("||a.example^$ipaddress=2001:DB8::9", "suffix", "a.example", (("ipaddress", "2001:db8::9"),)),
    ("$doc,ipaddress=203.0.113.7", "ip", "203.0.113.7", ()),          # a literal $ipaddress with no name
    ("|a.example^$client=192.168.1.30,badfilter", "exact", "a.example", (("client", "192.168.1.30"), ("badfilter", ""))),
])
def test_dns_options_compile_to_their_canonical_form(line, match, value, fields):
    [rule] = FilterListParser(clients=_Household()).parse(line).rules

    assert (rule.match, rule.value, rule.modifiers.fields()) == (match, value, fields)


@pytest.mark.parametrize("value, rewrite", [
    ("192.168.1.60", "NOERROR;A;192.168.1.60"),
    ("2001:DB8::60", "NOERROR;AAAA;2001:db8::60"),
    ("NAS.Example.", "NOERROR;CNAME;nas.example"),
    ("refused", "REFUSED;;"),
    ("NXDOMAIN", "NXDOMAIN;;"),
    ("noerror;a;192.168.1.60", "NOERROR;A;192.168.1.60"),
    ("NOERROR;MX;10 MX.example", "NOERROR;MX;10 mx.example"),
    ("NOERROR;SRV;10 60 5060 sip.example", "NOERROR;SRV;10 60 5060 sip.example"),
    ("NOERROR;TXT;v=spf1 -all", "NOERROR;TXT;v=spf1 -all"),
    ("NOERROR;PTR;nas.example", "NOERROR;PTR;nas.example"),
    ("NOERROR;;", "NOERROR;;"),
    ("SERVFAIL;;", "SERVFAIL;;"),
    (r"NOERROR;TXT;a\,b", "NOERROR;TXT;a,b"),                  # an escaped comma
    ("", "NOERROR;;"),                                         # $dnsrewrite alone: an empty answer
])
def test_both_dnsrewrite_forms_and_empty_compile_to_one_answer(value, rewrite):
    [rule] = FilterListParser().parse(f"||a.example^$dnsrewrite={value}").rules

    assert rule.modifiers.rewrite == rewrite


@pytest.mark.parametrize("line, rewrite", [
    ("@@||a.example^$dnsrewrite", ""),                         # every custom answer for the name
    ("@@||a.example^$dnsrewrite=192.168.1.60", "NOERROR;A;192.168.1.60"),
    ("||a.example^$empty", "NOERROR;;"),
])
def test_an_exception_turns_off_custom_answers_by_value_or_all(line, rewrite):
    [rule] = FilterListParser().parse(line).rules

    assert (rule.allow, rule.modifiers.rewrite) == (line.startswith("@@"), rewrite)


@pytest.mark.parametrize("line, rewrite", [
    ("192.168.1.60 nas.example", "NOERROR;A;192.168.1.60"),
    ("2001:db8::60 nas.example", "NOERROR;AAAA;2001:db8::60"),
    ("::ffff:192.168.1.60 nas.example", None),                 # IPv4-mapped: not an answer
    ("fe80::1%eth0 nas.example", None),                        # scoped: no other device reaches it
])
def test_a_hosts_line_with_a_real_address_answers_with_it(line, rewrite):
    parsed = FilterListParser().parse(line)

    if rewrite is None:
        assert (parsed.rules, parsed.skipped_by) == ([], {"bad_modifier": 1})
    else:
        assert parsed.rules == [FilterRule(False, "exact", "nas.example", False, modifiers=Modifiers(rewrite=rewrite))]


def test_client_names_resolve_through_the_directory_and_unknown_ones_are_skipped():
    text = "||a.example^$client=Kids Tablet\n||b.example^$client=nobody\n||c.example^$client=192.168.1.30"

    with_directory = FilterListParser(clients=_Household()).parse(text)
    without = FilterListParser().parse(text)

    assert [rule.modifiers.client for rule in with_directory.rules] == ["device:4", "192.168.1.30"]
    assert (with_directory.skipped_by, without.skipped_by) == ({"unknown_client": 1}, {"unknown_client": 2})


@pytest.mark.parametrize("line, values", [
    ("*$doc,to=a.example|b.example", [("a.example", ""), ("b.example", "")]),        # covered: plain names
    ("*$doc,to=~a.example", [(EVERY_NAME, "a.example")]),                             # every name but these
    ("||cdn.example^$to=~img.cdn.example", [("cdn.example", "img.cdn.example")]),
    ("||cdn.example^$denyallow=a.cdn.example,to=~b.cdn.example", [("cdn.example", "a.cdn.example|b.cdn.example")]),
    ("||ads.example^$to=x.ads.example|y.ads.example", [("ads.example", "")]),        # narrowed, not spared
])
def test_to_exclusions_spare_names_and_to_narrows_other_patterns(line, values):
    rules = FilterListParser().parse(line).rules

    assert [(rule.value, rule.modifiers.denyallow) for rule in rules] == values


def test_an_exception_list_keeps_each_rules_options():
    [rule] = FilterListParser(allowlist=True).parse("||a.example^$dnstype=AAAA").rules

    assert (rule.allow, rule.modifiers) == (True, Modifiers(dnstype="28"))


@pytest.mark.parametrize("line, fetched, rules", [
    ("||nas.example^$dnsrewrite=192.168.1.60", True, 0),       # a subscribed list can't send a name home
    ("192.168.1.60 nas.example", True, 0),
    ("||nas.example^$dnsrewrite=fd00::60", True, 0),
    ("||cgnat.example^$dnsrewrite=100.64.0.1", True, 0),
    ("||sink.example^$dnsrewrite=0.0.0.0", True, 1),          # a null address blocks
    ("||away.example^$dnsrewrite=203.0.113.50", True, 1),
    ("@@||nas.example^$dnsrewrite=192.168.1.60", True, 1),    # turning one off is fine
    ("||nas.example^$dnsrewrite=192.168.1.60", False, 1),      # the household's own list can
])
def test_a_fetched_lists_custom_answer_never_gives_a_home_network_address(line, fetched, rules):
    parsed = FilterListParser(fetched=fetched).parse(line)

    assert (len(parsed.rules), parsed.skipped_by) == (rules, {} if rules else {"bad_modifier": 1})


@pytest.mark.parametrize("value", [
    pytest.param("NOERROR;MX;\u00b2 mx.example", id="a-digit-int-refuses"),
    pytest.param(f"NOERROR;MX;{'9' * 5000} mx.example", id="more-digits-than-int-reads"),
    pytest.param("NOERROR;MX;65536 mx.example", id="past-the-largest"),
])
def test_a_number_dns_cant_hold_skips_only_its_rule(value):
    parsed = FilterListParser().parse(f"||a.example^$dnsrewrite={value}\n||b.example^")

    assert [rule.modifiers.rewrite for rule in parsed.rules] == [None]
