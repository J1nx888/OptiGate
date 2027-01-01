"""The DNS contract every integration used on the service's own website
must meet (integration_registry.Site; internal #140, Q11): a switched-on person's
device the proxy can't decrypt is denied the site, since only the
integration's check in the proxy can decide requests there. Checked for each
registered site integration and for a made-up one, so a new integration
needs no change to the builder, against the rules of the OptiGate DNS App's
policy.json (controller/dns_policy.py)."""
from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import datetime, timezone

import pytest

import db
import dns_policy
import dns_rules
import integration_registry as registry
from test_integration_registry import _with_example_site

BLOCK = "192.168.1.254"
_n = itertools.count(1)


def _entries():
    """The registered site integrations, then the made-up one (added by the fixture)."""
    return [*(entry.key for entry in registry.with_site()), "examplechat"]


@pytest.fixture(params=_entries())
def entry(request, monkeypatch):
    if request.param == "examplechat":
        return _with_example_site(monkeypatch)
    return registry.get(request.param)


def _device(conn, ip, *, bump=True, switched_on_for=None):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, 'K', 'x', ?)",
        (f"kid{next(_n)}", db.now_iso()),
    ).lastrowid
    mac = f"aa:bb:cc:dd:41:{next(_n):02x}"
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) VALUES (?, ?, ?, 1, ?)",
        (mac, uid, int(bump), db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'active_scan', 1)", (did, mac, ip, db.now_iso(), db.now_iso()),
    )
    if switched_on_for is not None:
        conn.execute("INSERT INTO integration_people (integration, user_id) VALUES (?, ?)",
                     (switched_on_for.key, uid))
    return uid


def _site_denies(conn, entry):
    """The clients of each policy rule that denies the site, with its match."""
    db.set_setting(conn, "local_network", "")
    wanted = dns_rules.Match.for_pattern(entry.site.domain_pattern).to_json()
    rules = dns_policy.PolicyCompiler(conn, BLOCK).compile(datetime.now(timezone.utc))["rules"]
    found = [rule for rule in rules if rule["action"] == "deny" and rule["match"] == wanted]
    for rule in found:
        assert rule["block_page"] is True and rule["report"] is None, rule
    return [set(rule["clients"]) for rule in found]


def _other_host_denies(conn, entry):
    """The clients of each policy rule that denies the integration's other hosts."""
    db.set_setting(conn, "local_network", "")
    rules = dns_policy.PolicyCompiler(conn, BLOCK).compile(datetime.now(timezone.utc))["rules"]
    wanted = {"exact": sorted(entry.site.denied_hosts)}
    found = [rule for rule in rules if rule["match"] == wanted]
    for rule in found:
        assert (rule["action"], rule["block_page"], rule["report"]) == ("deny", True, None), rule
    return [set(rule["clients"]) for rule in found]


def test_the_denied_hosts_are_distinct_names_a_rule_can_carry(entry):
    assert isinstance(entry.site.denied_hosts, tuple)
    assert len(set(entry.site.denied_hosts)) == len(entry.site.denied_hosts)
    for host in entry.site.denied_hosts:
        assert dns_rules.Match.for_hosts((host,)).to_json() == {"exact": [host]}


def test_the_denied_hosts_are_denied_on_every_device_of_a_switched_on_person_only(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.210", switched_on_for=entry)
    _device(conn, "192.168.1.211", bump=False, switched_on_for=entry)
    _device(conn, "192.168.1.212")
    expected = [{"192.168.1.210", "192.168.1.211"}] if entry.site.denied_hosts else []
    assert _other_host_denies(conn, entry) == expected


def test_the_denied_hosts_are_not_denied_while_off_or_on_for_nobody(conn, entry):
    _device(conn, "192.168.1.210", switched_on_for=entry)
    assert _other_host_denies(conn, entry) == []

    conn.execute("DELETE FROM integration_people WHERE integration = ?", (entry.key,))
    db.set_setting(conn, entry.enabled_setting, "1")
    assert _other_host_denies(conn, entry) == []


def test_a_site_without_denied_hosts_has_the_rules_it_had_before(conn, monkeypatch):
    entry = _with_example_site(monkeypatch)
    bare = replace(entry, site=replace(entry.site, denied_hosts=()))
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.210", switched_on_for=entry)
    _device(conn, "192.168.1.211", bump=False, switched_on_for=entry)
    rules = dns_rules.SiteRules(conn, dns_rules.EligibleDevices.load(conn), [bare]).rules()
    assert [rule.to_json() for rule in rules] == [{
        "action": "deny", "match": {"suffix": "chat.example.com"}, "clients": ["192.168.1.211"],
        "block_page": True, "report": None,
    }]


def test_the_site_pattern_is_the_site_host_and_its_subdomains(entry):
    match = dns_rules.Match.for_pattern(entry.site.domain_pattern)
    assert match.kind == "suffix" and match.values == (entry.site.host,)


def test_nothing_while_the_household_switch_is_off(conn, entry):
    _device(conn, "192.168.1.200", bump=False, switched_on_for=entry)
    assert _site_denies(conn, entry) == []


def test_nothing_for_a_person_who_is_not_switched_on(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.200", bump=False)
    assert _site_denies(conn, entry) == []


def test_a_device_the_proxy_decrypts_is_not_denied(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.200", switched_on_for=entry)
    assert _site_denies(conn, entry) == []


def test_a_device_the_proxy_cannot_decrypt_is_denied_the_site(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.201", bump=False, switched_on_for=entry)
    _device(conn, "192.168.1.202", switched_on_for=entry)
    _device(conn, "192.168.1.203", bump=False)
    assert _site_denies(conn, entry) == [{"192.168.1.201"}]


def test_the_sites_domain_row_never_gets_the_bump_hard_deny(conn, entry):
    """The switch's row for the site stays out of the household's bump
    deny, which would reach everyone the integration isn't switched on for."""
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.204", bump=False, switched_on_for=entry)
    _device(conn, "192.168.1.205", bump=False)
    conn.execute("INSERT INTO domains (pattern, mode, kind, is_global, protected, created_at) "
                 "VALUES (?, 'bump', 'generic', 1, 1, ?)", (entry.site.domain_pattern, db.now_iso()))
    assert _site_denies(conn, entry) == [{"192.168.1.204"}]
