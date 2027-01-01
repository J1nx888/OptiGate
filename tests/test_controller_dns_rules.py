"""controller/dns_rules.py: the structured rule sources policy.json is compiled from."""
from __future__ import annotations

import ipaddress
import re
import time
from datetime import datetime, timezone

import pytest

import db
import dns_rules
import dns_sets
import matching
import policy_state
from dns_contract import build_fixture as contract

BP = contract.BLOCK_PAGE_IP


def _rules_json(rules):
    return [rule.to_json() for rule in rules]


def _device(conn, mac, ip, *, ignored=False, with_device=True):
    device_id = None
    if with_device:
        device_id = conn.execute(
            "INSERT INTO devices (mac_address, ignored, created_at) VALUES (?, ?, ?)", (mac, int(ignored), db.now_iso())
        ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, ?, ?, ?, ?, 'active_scan', 1)",
        (device_id, mac, ip, db.now_iso(), db.now_iso()),
    )


# ---- Match ----

def test_a_plain_escaped_domain_pattern_becomes_a_lower_case_suffix_match():
    assert dns_rules.Match.for_pattern(r"crunchyroll\.com").to_json() == {"suffix": "crunchyroll.com"}
    assert dns_rules.Match.for_pattern(r"CrunchyRoll\.COM").to_json() == {"suffix": "crunchyroll.com"}


def test_both_hyphen_spellings_of_one_domain_are_the_same_match_but_keep_their_own_source():
    escaped = dns_rules.Match.for_pattern(r"app\-measurement\.com")
    plain = dns_rules.Match.for_pattern(r"app-measurement\.com")
    assert escaped == plain
    assert escaped.to_json() == {"suffix": "app-measurement.com"}
    assert (escaped.source, plain.source) == (r"app\-measurement\.com", r"app-measurement\.com")


def test_a_wildcard_or_bare_dot_pattern_stays_its_anchored_regex_body():
    assert dns_rules.Match.for_pattern(r"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com").to_json() == {
        "regex": r"(?i)(?:^|\.)(?:[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com)$"
    }
    # A bare dot is a regex "any character": as a suffix it would match less than the regex does.
    assert dns_rules.Match.for_pattern("use-application-dns.net").kind == "regex"
    assert dns_rules.Match.for_pattern(r"\.example\.com").kind == "regex"


@pytest.mark.parametrize("pattern", [r"crunchyroll\.com", r"app\-measurement\.com", r"x-y\.example\.co\.uk"])
def test_a_suffix_match_means_exactly_what_the_regex_body_it_came_from_means(pattern):
    suffix = dns_rules.Match.for_pattern(pattern).values[0]
    body = matching.domain_suffix_regex_body(pattern)
    hosts = [suffix, "www." + suffix, "a.b." + suffix, "evil" + suffix, suffix + ".evil", "x" + suffix[1:],
             suffix.replace(".", "x", 1), "co.uk", "example.co.uk"]
    for host in hosts:
        assert (host == suffix or host.endswith("." + suffix)) == bool(re.search(body, host, re.IGNORECASE)), host


def test_exact_names_keep_their_order_and_sort_in_json():
    match = dns_rules.Match.for_hosts(("youtube.com", "www.youtube.com", "m.youtube.com"))
    assert match.values == ("youtube.com", "www.youtube.com", "m.youtube.com")
    assert match.to_json() == {"exact": ["m.youtube.com", "www.youtube.com", "youtube.com"]}


def test_a_match_refuses_values_the_plugin_could_not_use():
    for kind, values in (("exact", ("WWW.example.com",)), ("suffix", ("example.com.",)), ("suffix", ("a.com", "b.com")),
                         ("regex", ("(?:^|\\.)x$",)), ("exact", ()), ("glob", ("x.com",))):
        with pytest.raises(ValueError):
            dns_rules.Match(kind, values)


# ---- PolicyRule ----

def test_each_action_has_exactly_its_own_json_keys():
    match = dns_rules.Match.for_hosts(("x.example",))
    assert set(dns_rules.PolicyRule("deny", match, None).to_json()) == {"action", "match", "clients", "block_page", "report"}
    assert set(dns_rules.PolicyRule("nxdomain", match, None).to_json()) == {"action", "match", "clients"}
    assert set(dns_rules.PolicyRule("strip_https", match, None).to_json()) == {"action", "match", "clients"}
    assert set(dns_rules.PolicyRule("bypass", match, None).to_json()) == {"action", "match", "clients", "qtypes"}


def test_rule_json_sorts_its_clients_and_lists_each_once():
    rule = dns_rules.PolicyRule(
        "deny", dns_rules.Match.for_hosts(("x.example",)), ("192.168.1.20", "192.168.1.10", "192.168.1.20"),
    )
    assert rule.to_json()["clients"] == ["192.168.1.10", "192.168.1.20"]


def test_a_rule_refuses_fields_its_action_does_not_have_and_clients_that_are_not_ipv4():
    match = dns_rules.Match.for_hosts(("x.example",))
    for kwargs in (
        {"action": "bypass", "clients": None, "block_page": True},
        {"action": "strip_https", "clients": None, "report": "dns_hard_deny"},
        {"action": "deny", "clients": None, "qtypes": ("A",)},
        {"action": "bypass", "clients": None, "qtypes": ("MX",)},
        {"action": "deny", "clients": ()},
        {"action": "deny", "clients": ("not-an-ip",)},
        {"action": "allow", "clients": None},
    ):
        with pytest.raises(ValueError):
            dns_rules.PolicyRule(match=match, **kwargs)


# ---- the rule sources, on the contract household ----

def test_bump_and_splice_denies_carry_the_block_page_and_the_hard_deny_report(conn):
    contract.create_household(conn)
    devices = dns_rules.EligibleDevices.load(conn)

    assert _rules_json(dns_rules.DomainDenyRules(conn, devices, "bump").rules()) == [
        {"action": "deny", "match": {"suffix": "crunchyroll.com"},
         "clients": ["192.168.1.10", "192.168.1.30", "192.168.1.40", "192.168.1.50"], "block_page": True, "report": "dns_hard_deny"},
    ]
    assert _rules_json(dns_rules.DomainDenyRules(conn, devices, "splice").rules()) == [
        {"action": "deny", "match": {"suffix": "example.com"},
         "clients": ["192.168.1.30", "192.168.1.40", "192.168.1.50"], "block_page": True, "report": "dns_hard_deny"},
    ]
    with pytest.raises(ValueError):
        dns_rules.DomainDenyRules(conn, devices, "trusted")


def test_youtube_denies_are_off_the_report_and_the_embed_host_is_bypassed_for_addresses_only(conn):
    contract.create_household(conn)
    rules = dns_rules.EmbeddedPlayerRules(conn, dns_rules.EligibleDevices.load(conn), contract.NOW).rules()

    assert _rules_json(rules) == [
        {"action": "deny", "match": {"exact": ["m.youtube.com", "music.youtube.com", "www.youtube.com",
                                               "www.youtubeeducation.com", "youtube.com", "youtube.googleapis.com"]},
         "clients": ["192.168.1.20"], "block_page": True, "report": None},
        {"action": "deny", "match": {"exact": ["m.youtube.com", "music.youtube.com", "www.youtube-nocookie.com",
                                               "www.youtube.com", "www.youtubeeducation.com", "youtube.com",
                                               "youtube.googleapis.com"]},
         "clients": ["192.168.1.10"], "block_page": True, "report": None},
        {"action": "bypass", "match": {"exact": ["www.youtube-nocookie.com"]},
         "clients": ["192.168.1.20"], "qtypes": ["A", "AAAA"]},
    ]


def test_ech_strip_covers_every_name_for_the_bump_device_only(conn):
    contract.create_household(conn)
    rules = dns_rules.EchStripRules(dns_rules.EligibleDevices.load(conn)).rules()

    assert _rules_json(rules) == [
        {"action": "strip_https", "match": {"regex": "(?i)^.*$"}, "clients": ["192.168.1.20"]},
    ]


def test_always_allow_is_a_bypass_for_everyone_or_its_people_and_never_for_a_curated_site(conn):
    contract.create_household(conn)
    conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 1, ?)", (r"example\.com", db.now_iso())
    )
    rules = dns_rules.AlwaysAllowRules(conn, dns_rules.EligibleDevices.load(conn)).rules()

    assert _rules_json(rules) == [
        {"action": "bypass", "match": {"suffix": "ads.example.net"}, "clients": None, "qtypes": None},
        {"action": "bypass", "match": {"regex": r"(?i)(?:^|\.)(?:[a-z0-9_-]*\.cdn\.example\.org)$"},
         "clients": ["192.168.1.30"], "qtypes": None},
        {"action": "bypass", "match": {"suffix": "app-measurement.com"},
         "clients": ["192.168.1.10", "192.168.1.20"], "qtypes": None},
        {"action": "bypass", "match": {"suffix": "ok.bigsite.example"},
         "clients": ["192.168.1.10", "192.168.1.20"], "qtypes": None},
        {"action": "bypass", "match": {"suffix": "cdn.ads.example"},
         "clients": ["192.168.1.10", "192.168.1.20"], "qtypes": None},
    ]


def test_the_anti_doh_canary_is_nxdomain_and_providers_are_plain_suffix_denies_off_the_report():
    rules = _rules_json(dns_rules.AntiDohRules().rules())

    assert rules[0] == {"action": "nxdomain", "match": {"exact": ["use-application-dns.net"]}, "clients": None}
    assert rules[1:] == [
        {"action": "deny", "match": {"suffix": domain}, "clients": None, "block_page": False, "report": None}
        for domain in dns_rules.DOH_PROVIDER_DOMAINS
    ]


def test_eligible_devices_leave_out_ignored_devices_and_keep_orphaned_bindings(conn):
    _device(conn, "aa:bb:cc:dd:ee:20", "192.168.1.20")
    _device(conn, "aa:bb:cc:dd:ee:10", "192.168.1.10")
    _device(conn, "aa:bb:cc:dd:ee:30", "192.168.1.30", ignored=True)
    _device(conn, "aa:bb:cc:dd:ee:40", "192.168.1.40", with_device=False)
    _device(conn, "aa:bb:cc:dd:ee:41", "192.168.1.10")

    devices = dns_rules.EligibleDevices.load(conn)

    assert devices.ips() == ["192.168.1.10", "192.168.1.10", "192.168.1.20", "192.168.1.40"]
    assert devices.addresses() == ["192.168.1.10", "192.168.1.20", "192.168.1.40"]
    assert len(devices) == 4


# ---- categories and native frees ----

def _category(conn, name, patterns, *, is_global=0):
    category_id = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, ?)", (name, is_global, db.now_iso())
    ).lastrowid
    for pattern in patterns:
        conn.execute(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
            (category_id, pattern, db.now_iso()),
        )
    return category_id


def test_category_coverage_keys_spellings_by_domain_and_skips_categories_over_the_cap(conn):
    _device(conn, "aa:bb:cc:dd:ee:10", "192.168.1.10")
    _category(conn, "Active", [r"app\-measurement\.com"], is_global=1)
    _category(conn, "Inactive", [r"app-measurement\.com"])
    _category(conn, "Big", [r"a\.example\.com", r"b\.example\.com"], is_global=1)
    devices = dns_rules.EligibleDevices.load(conn)

    coverage = dns_rules.CategoryCoverage.load(conn, devices, contract.NOW, max_domains=1)

    assert coverage.keys() == ["app-measurement.com"]
    assert coverage.spelling("app-measurement.com") == r"app\-measurement\.com"
    assert coverage.denied_ips("app-measurement.com") == {"192.168.1.10"}
    assert coverage.assigned_keys() == {"app-measurement.com"}


def _coverage_of(keys: dict[str, str]) -> dns_rules.CategoryCoverage:
    """A coverage over `keys`, each key mapped to its stored spelling."""
    return dns_rules.CategoryCoverage({key: {"192.168.1.10"} for key in keys}, keys, set())


@pytest.mark.parametrize("host, expected", [
    ("roblox.com", {"roblox.com"}),
    ("ecsv2.roblox.com", {"roblox.com"}),
    ("a.b.roblox.com", {"roblox.com", "b.roblox.com"}),
    ("b.roblox.com", {"roblox.com", "b.roblox.com"}),
    ("evilroblox.com", set()),
    ("roblox.com.attacker.example", set()),
    ("com", set()),
    ("under_score.example", {"under_score.example"}),
    ("www.under_score.example", {"under_score.example"}),
    ("underXscore.example", set()),
    ("cdn7.tracker.example", {r"cdn\d+.tracker.example"}),
    ("cdnx.tracker.example", set()),
    ("", set()),
])
def test_covering_keys_finds_a_key_for_itself_and_its_subdomains_only(host, expected):
    coverage = _coverage_of({
        "roblox.com": r"roblox\.com",
        "b.roblox.com": r"b\.roblox\.com",
        "under_score.example": r"under_score\.example",
        r"cdn\d+.tracker.example": r"cdn\d+\.tracker\.example",
    })

    assert set(coverage.covering_keys(host)) == expected


def test_covering_keys_names_a_key_once():
    coverage = _coverage_of({"roblox.com": r"roblox\.com", "under_score.example": r"under_score\.example"})

    assert coverage.covering_keys("roblox.com") == ["roblox.com"]
    assert coverage.covering_keys("under_score.example") == ["under_score.example"]


def test_covering_keys_cost_does_not_grow_with_the_number_of_plain_keys():
    # Comparing each host with each key takes several seconds here; the budget is far above a suffix lookup.
    key_count = 50_000
    host_count = 200
    budget_seconds = 1.0
    coverage = _coverage_of({f"site{number}.example": rf"site{number}\.example" for number in range(key_count)})
    hosts = [f"www.site{number}.example" for number in range(host_count)]

    started = time.perf_counter()
    covered = [coverage.covering_keys(host) for host in hosts]
    elapsed = time.perf_counter() - started

    assert covered == [[f"site{number}.example"] for number in range(host_count)]
    assert elapsed < budget_seconds


def test_native_frees_are_exact_host_bypasses_for_an_idle_assigned_category_and_skip_odd_report_rows(conn):
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    games = _category(conn, "Games", [r"roblox\.com"])
    school = conn.execute(
        "INSERT INTO schedules (name, time_zone, is_global, created_at) VALUES ('School', 'UTC', 1, ?)", (db.now_iso(),)
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, 'mon', '08:00', '15:00')",
        (school,),
    )
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, games))
    monday_evening = datetime(2026, 8, 31, 20, 0, tzinfo=timezone.utc)
    for host in ("ecsv2.roblox.com", "bad host.roblox.com", "www.youtube.com"):
        conn.execute(
            "INSERT INTO access_log (ts, username, domain, allowed, reason) VALUES (?, 'x', ?, 0, 'dns_native_filter_deny')",
            ("2026-08-31T19:00:00Z", host),
        )
    devices = dns_rules.EligibleDevices.load(conn)
    coverage = dns_rules.CategoryCoverage.load(conn, devices, monday_evening)

    rules = dns_rules.NativeFreeRules(conn, devices, coverage, monday_evening).rules()

    assert _rules_json(rules) == [
        {"action": "bypass", "match": {"exact": ["ecsv2.roblox.com"]}, "clients": None, "qtypes": None},
    ]


# ---- quarantine (internal #174) ----

def test_a_quarantined_device_gets_every_name_answered_with_the_box_and_no_report_reason(conn):
    contract.create_household(conn)

    assert _rules_json(dns_rules.HeldDeviceRules(conn, BP).rules()) == [
        {"action": "deny", "match": {"regex": "(?i)^.*$"}, "clients": ["192.168.1.50"], "block_page": True,
         "report": None},
    ]


def test_quarantine_names_exactly_the_firewalls_set_and_nothing_without_a_box_address(conn):
    policy_state.write_desired_policy(conn, {"quarantine": ["192.168.1.61", "192.168.1.60"], "authenticated": []})

    assert dns_rules.HeldDeviceRules(conn, BP).rules()[0].clients == ("192.168.1.60", "192.168.1.61")
    assert dns_rules.HeldDeviceRules(conn, None).rules() == []


def test_a_device_that_has_not_signed_in_gets_no_lookup_upstream_either(conn):
    """internal #823: its lookups could carry data out before anyone signed in."""
    policy_state.write_desired_policy(
        conn, {"quarantine": ["192.168.1.61"], "unauthenticated": ["192.168.1.62"], "authenticated": ["192.168.1.70"]})

    paused, waiting = _rules_json(dns_rules.HeldDeviceRules(conn, BP).rules())

    assert (paused["clients"], "address" in paused) == (["192.168.1.61"], False)
    assert waiting == {
        "action": "deny", "match": {"regex": "(?i)^.*$"}, "clients": ["192.168.1.62"], "block_page": True,
        "report": None, "address": dns_rules.SIGN_IN_ADDRESS,
    }


def test_before_sign_in_the_answer_is_not_a_private_address(conn):
    """Android can take a private one for "no internet" and never offer the sign-in page."""
    private = [ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")]

    assert not any(ipaddress.ip_address(dns_rules.SIGN_IN_ADDRESS) in net for net in private)


def test_without_a_box_address_a_device_that_has_not_signed_in_is_still_held(conn):
    policy_state.write_desired_policy(conn, {"quarantine": ["192.168.1.61"], "unauthenticated": ["192.168.1.62"]})

    (rule,) = dns_rules.HeldDeviceRules(conn, None).rules()

    assert rule.clients == ("192.168.1.62",)


def test_an_address_belongs_on_a_block_page_only():
    with pytest.raises(ValueError, match="block page"):
        dns_rules.PolicyRule("deny", dns_rules.Match("regex", ("(?i)^.*$",)), None, address="192.0.2.1")


def test_no_quarantine_rule_when_nobody_is_quarantined_or_nothing_was_computed_yet(conn):
    assert dns_rules.HeldDeviceRules(conn, BP).rules() == []

    policy_state.write_desired_policy(conn, {"quarantine": [], "authenticated": ["192.168.1.70"]})

    assert dns_rules.HeldDeviceRules(conn, BP).rules() == []


def test_embedded_player_rules_follow_the_integration_registry(conn):
    """internal #172: the household switch is read through integration_registry."""
    contract.create_household(conn)
    db.set_setting(conn, "yt_enabled", "0")

    assert dns_rules.EmbeddedPlayerRules(conn, dns_rules.EligibleDevices.load(conn), contract.NOW).rules() == []


def test_a_quarantine_entry_that_is_not_ipv4_is_left_out_instead_of_stopping_the_policy(conn):
    policy_state.write_desired_policy(conn, {"quarantine": ["", "192.168.1.60", "fe80::1"]})

    assert _rules_json(dns_rules.HeldDeviceRules(conn, BP).rules())[0]["clients"] == ["192.168.1.60"]


def test_a_binding_without_a_usable_address_is_left_out_of_every_rule_source(conn):
    _device(conn, "aa:bb:cc:dd:ee:10", "192.168.1.10")
    _device(conn, "aa:bb:cc:dd:ee:11", "")

    assert dns_rules.EligibleDevices.load(conn).ips() == ["192.168.1.10"]


def _category_rules(conn, now=contract.NOW):
    def lists(category_id):
        return dns_sets.CategoryEntries.read(conn, category_id)

    return dns_rules.CategoryRules(conn, dns_rules.EligibleDevices.load(conn), now, lists).rules()


def _device_id(conn, mac):
    return conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac,)).fetchone()["id"]


def test_a_category_names_its_devices_or_null_for_everyone_and_a_schedule_counts_only_while_active(conn):
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _device(conn, "aa:bb:cc:dd:ee:60", "192.168.1.60")
    games = _category(conn, "Games", [r"roblox\.com"])
    music = _category(conn, "Music", [r"spotify\.com"])
    conn.execute(
        "INSERT INTO category_devices (category_id, device_id) VALUES (?, ?)", (music, _device_id(conn, "aa:bb:cc:dd:ee:50"))
    )
    school = conn.execute(
        "INSERT INTO schedules (name, time_zone, is_global, created_at) VALUES ('School', 'UTC', 1, ?)", (db.now_iso(),)
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, 'mon', '08:00', '15:00')",
        (school,),
    )
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, games))

    during = _category_rules(conn, datetime(2026, 8, 31, 9, 0, tzinfo=timezone.utc))
    after = _category_rules(conn, datetime(2026, 8, 31, 20, 0, tzinfo=timezone.utc))

    assert [(rule.name, rule.clients) for rule in during] == [("Games", None), ("Music", ("192.168.1.50",))]
    assert [(rule.name, rule.clients) for rule in after] == [("Music", ("192.168.1.50",))]


@pytest.mark.parametrize("stored", [r"app-measurement\.com", r"app\-measurement\.com", "app-measurement.com"])
def test_an_entry_in_any_stored_spelling_is_excepted_by_a_domains_rows_grants_or_else_by_always_allow(conn, stored):
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _device(conn, "aa:bb:cc:dd:ee:60", "192.168.1.60")
    _category(conn, "Social", [stored, r"tiktok\.com"], is_global=1)
    allow = conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
        (r"app\-measurement\.com", db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_adguard_allowlist (device_id, allowlist_id) VALUES (?, ?)",
        (_device_id(conn, "aa:bb:cc:dd:ee:50"), allow),
    )
    tiktok = conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'splice', 'generic', 0, ?)",
        (r"tiktok\.com", db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (_device_id(conn, "aa:bb:cc:dd:ee:60"), tiktok)
    )

    [rule] = _category_rules(conn)

    assert rule.to_json()["except"] == [
        {"key": "app-measurement.com", "clients": ["192.168.1.50"]},
        {"key": "tiktok.com", "clients": ["192.168.1.60"]},
    ]


def test_a_category_over_the_cap_yields_to_a_bypass_and_never_asks_for_the_block_page(conn, monkeypatch):
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 1)
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _category(conn, "Small", [r"roblox\.com"], is_global=1)
    _category(conn, "Big", [r"a\.example", r"b\.example"], is_global=1)

    small, big = _category_rules(conn)

    assert (small.block_page, small.yields_to_bypass) == (True, False)
    assert (big.block_page, big.yields_to_bypass) == (False, True)


def test_a_category_without_entries_or_without_anyone_it_applies_to_is_left_out(conn):
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _category(conn, "Empty", [], is_global=1)
    _category(conn, "Unassigned", [r"roblox\.com"])

    assert _category_rules(conn) == []


def test_the_version_and_the_regex_entries_come_from_the_category_list(conn):
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    games = _category(conn, "Games", [r"roblox\.com", r"[a-z0-9_-]*\.roblox\.qq\.com"], is_global=1)
    conn.execute("UPDATE categories SET domains_version = 42 WHERE id = ?", (games,))

    [rule] = _category_rules(conn)

    assert (rule.version, rule.regex) == (42, (r"(?i)(?:^|\.)(?:[a-z0-9_-]*\.roblox\.qq\.com)$",))


def test_a_category_rule_refuses_what_the_plugin_would_refuse():
    body = r"(?i)(?:^|\.)(?:[a-z0-9_-]*\.roblox\.qq\.com)$"
    good = {"category_id": 1, "name": "Games", "version": 7, "regex": (body,), "clients": None,
            "block_page": True, "yields_to_bypass": False}
    dns_rules.CategoryRule(**good)
    twice = (dns_rules.CategoryException("a.example", ("192.168.1.10",)),) * 2

    for change in (
        {"category_id": 0}, {"version": -1}, {"version": 2**63}, {"regex": ("(?i)roblox",)},
        {"clients": ()}, {"clients": ("::1",)}, {"yields_to_bypass": True}, {"exceptions": twice},
        {"answer": "refused"}, {"answer": "nxdomain"},
    ):
        with pytest.raises(ValueError):
            dns_rules.CategoryRule(**{**good, **change})


def test_a_category_answered_with_a_refusal_never_asks_for_the_block_page():
    rule = dns_rules.CategoryRule(1, "Relay", 7, (), None, block_page=False, yields_to_bypass=False, answer="nodata")

    assert rule.to_json()["answer"] == "nodata"


def test_every_category_carries_its_answer_and_a_service_whose_entries_all_ask_for_nxdomain_answers_so(conn):
    import service_catalog
    from service_categories import ServiceCategories

    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _category(conn, "Games", [r"roblox\.com"], is_global=1)
    relay = service_catalog.CatalogService("relay", "Relay", "privacy", ("||mask.relay.example^$dnsrewrite=NXDOMAIN",))
    chat = service_catalog.CatalogService("chat", "Chat", "messenger", ("||chat.example^",))
    store = service_catalog.ServiceCatalogStore(conn)
    store.replace(service_catalog.ServiceCatalog([relay, chat]), db.now_iso())
    with db.transaction(conn):
        for service in (relay, chat):
            category_id, _ = ServiceCategories(conn, store).turn_on(service, db.now_iso())
            conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (category_id,))

    rules = {rule.name: rule for rule in _category_rules(conn)}

    assert {name: (rule.answer, rule.block_page) for name, rule in rules.items()} == {
        "Games": ("block", True), "Relay": ("nxdomain", False), "Chat": ("block", True),
    }
    assert all("answer" in rule.to_json() for rule in rules.values())


def test_a_services_wildcard_entry_reaches_the_policy_as_a_wrapped_regex(conn):
    import service_catalog
    from service_categories import ServiceCategories

    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    chat = service_catalog.CatalogService("chat", "Chat", "messenger", ("||chat.example^", "||cdn*.chat.example^"))
    store = service_catalog.ServiceCatalogStore(conn)
    store.replace(service_catalog.ServiceCatalog([chat]), db.now_iso())
    with db.transaction(conn):
        category_id, _ = ServiceCategories(conn, store).turn_on(chat, db.now_iso())
        conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (category_id,))

    [rule] = _category_rules(conn)

    assert rule.regex == (r"(?i)(?:^|\.)(?:cdn.*\.chat\.example)$",)
    assert dns_sets.CategoryEntries.read(conn, category_id).regex == rule.regex


def test_an_exception_lists_only_the_devices_its_category_applies_to(conn):
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _device(conn, "aa:bb:cc:dd:ee:60", "192.168.1.60")
    games = _category(conn, "Games", [r"roblox\.com", r"lego\.com"])
    conn.execute(
        "INSERT INTO category_devices (category_id, device_id) VALUES (?, ?)", (games, _device_id(conn, "aa:bb:cc:dd:ee:50"))
    )
    conn.execute("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 1, ?)", (r"roblox\.com", db.now_iso()))

    [rule] = _category_rules(conn)

    assert rule.to_json()["clients"] == ["192.168.1.50"]
    assert rule.to_json()["except"] == [{"key": "roblox.com", "clients": ["192.168.1.50"]}]


def test_a_plain_entry_stored_with_capitals_keeps_its_own_key_so_its_exception_never_spares_the_lower_case_row(conn):
    # The two rows are two entries: an Always Allow for one spares a device from that entry only.
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    _device(conn, "aa:bb:cc:dd:ee:60", "192.168.1.60")
    _category(conn, "Social", [r"tiktok\.com", r"TikTok\.com"], is_global=1)
    allow = conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)", (r"TikTok\.com", db.now_iso())
    ).lastrowid
    conn.execute(
        "INSERT INTO device_adguard_allowlist (device_id, allowlist_id) VALUES (?, ?)",
        (_device_id(conn, "aa:bb:cc:dd:ee:50"), allow),
    )

    [rule] = _category_rules(conn)

    assert rule.regex == (r"(?i)(?:^|\.)(?:TikTok\.com)$",)
    assert rule.to_json()["except"] == [{"key": "TikTok.com", "clients": ["192.168.1.50"]}]


def _counts(statements):
    return [s for s in statements if "COUNT(*)" in s and "category_domains" in s]


def test_category_sizes_count_a_category_again_only_when_its_entries_change(conn):
    games = _category(conn, "Games", [r"roblox\.com"])
    music = _category(conn, "Music", [r"spotify\.com"])
    sizes = dns_rules.CategorySizes()
    statements = []
    conn.set_trace_callback(statements.append)

    assert sizes.load(conn) == {games: 1, music: 1}
    assert len(_counts(statements)) == 2

    statements.clear()
    assert sizes.load(conn) == {games: 1, music: 1}
    assert _counts(statements) == []

    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (games, r"lego\.com", db.now_iso()),
    )
    db.bump_category_domains_version(conn, games)
    conn.execute("DELETE FROM categories WHERE id = ?", (music,))
    statements.clear()

    assert sizes.load(conn) == {games: 2}
    assert len(_counts(statements)) == 1

def test_a_bad_client_address_is_refused_every_time_after_a_good_one_was_remembered():
    match = dns_rules.Match("suffix", ("example.com",))
    dns_rules.PolicyRule("deny", match, ("192.168.1.10",))
    dns_rules.PolicyRule("deny", match, ("192.168.1.10",))

    for _ in range(2):
        with pytest.raises(ValueError):
            dns_rules.PolicyRule("deny", match, ("192.168.1.10", "not-an-address"))


def test_category_applicability_works_each_category_out_once(conn):
    _device(conn, "02:00:00:00:00:01", "192.168.1.10")
    games = _category(conn, "Games", [r"roblox\.com"], is_global=1)
    category = conn.execute("SELECT * FROM categories WHERE id = ?", (games,)).fetchone()
    devices = dns_rules.EligibleDevices.load(conn)
    applicability = dns_rules.CategoryApplicability(conn, devices, contract.NOW)
    first = applicability.ips(category)
    statements = []
    conn.set_trace_callback(statements.append)

    assert applicability.ips(category) == first == ["192.168.1.10"]

    conn.set_trace_callback(None)
    assert statements == []


def test_a_schedule_that_does_not_reach_a_device_never_asks_the_clock(conn, monkeypatch):
    def clock_asked(*_args):
        raise AssertionError("the clock check ran for a schedule that doesn't reach this device")

    monkeypatch.setattr(dns_rules.schedule_eval, "schedule_is_active_for_device", clock_asked)
    devices = dns_rules.EligibleDevices(())
    applicability = dns_rules.CategoryApplicability(conn, devices, contract.NOW)
    device = {"id": 1, "user_id": None, "group_id": None}

    assert applicability._applies(device, {"id": 1, "is_global": 0}, [{"id": 1, "is_global": 0}]) is False


def test_a_restored_blank_category_row_still_blocks_and_stops_nothing_else(conn):
    """internal #463: a blank name or pattern (possible from a restore) made
    CategoryRule refuse, and every policy compile failed."""
    _device(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    blank = _category(conn, "", ["", r"[a-z]*\.roblox\.qq\.com"], is_global=1)
    _category(conn, "Music", [r"spotify\.com"], is_global=1)

    first, second = _category_rules(conn)

    assert first.name == dns_rules.CategoryRules.UNNAMED.format(id=blank)
    assert first.regex == (r"(?i)(?:^|\.)(?:[a-z]*\.roblox\.qq\.com)$",)
    assert second.name == "Music"
