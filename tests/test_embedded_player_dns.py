"""The DNS contract every integration watched through an embedded player
must meet (integration_registry.Embed), checked for each registered
integration and for a made-up one, so a new integration needs no change to
the builder, against the rules of the OptiGate DNS App's policy.json
(controller/dns_policy.py; internal #273)."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, replace
from datetime import datetime, timezone

import pytest

import db
import dns_policy
import dns_rules
import integration_registry as registry

BLOCK = "192.168.1.254"
_n = itertools.count(1)

EXAMPLE = replace(
    registry.get(registry.YOUTUBE), key="exampletv", name="ExampleTV", enabled_setting="exampletv_enabled",
    person_sql="SELECT 1 FROM integration_people WHERE integration = 'exampletv' AND user_id = ?",
    people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'exampletv'",
    embed=registry.Embed(host="player.example.com", domain_pattern=r"player\.example\.com",
                         domain_note="ExampleTV's player", site_hosts=("example.com", "www.example.com"),
                         blocking_hosts=("www.example.com", "player.example.com")),
)
ENTRIES = [*registry.embedded(), EXAMPLE]


@pytest.fixture(params=ENTRIES, ids=lambda entry: entry.key)
def entry(request, monkeypatch):
    if request.param is EXAMPLE:
        monkeypatch.setattr(registry, "_REGISTRY", (*registry.all_integrations(), EXAMPLE))
        monkeypatch.setattr(registry, "_BY_KEY", {e.key: e for e in registry._REGISTRY})
    return request.param


def _switch_on(conn, entry, user_id):
    """How each integration records a person as switched on."""
    if entry.key == registry.YOUTUBE:
        conn.execute("UPDATE users SET youtube_stage = 'curated' WHERE id = ?", (user_id,))
    else:
        conn.execute("INSERT INTO integration_people (integration, user_id) VALUES (?, ?)", (entry.key, user_id))


def _device(conn, ip, *, bump=True):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, 'K', 'x', ?)",
        (f"kid{next(_n)}", db.now_iso()),
    ).lastrowid
    mac = f"aa:bb:cc:dd:40:{next(_n):02x}"
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) VALUES (?, ?, ?, 1, ?)",
        (mac, uid, int(bump), db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'active_scan', 1)", (did, mac, ip, db.now_iso(), db.now_iso()),
    )
    return uid


@dataclass(frozen=True)
class Rule:
    """A player rule: a `deny` answered with the
    block page, or an `exempt` for the player's address lookups."""

    action: str
    hosts: frozenset[str]
    clients: frozenset[str]


class Policy:
    @staticmethod
    def _rules(conn):
        return dns_policy.PolicyCompiler(conn, BLOCK).compile(datetime.now(timezone.utc))["rules"]

    @classmethod
    def player_rules(cls, conn, entry):
        """The policy's rules that name the integration's player or sites."""
        names = {entry.embed.host, *entry.embed.site_hosts}
        rules = []
        for rule in cls._rules(conn):
            hosts = frozenset(rule["match"].get("exact", ()))
            if rule["action"] not in ("deny", "bypass") or not hosts & names:
                continue
            if rule["action"] == "deny":
                assert rule["block_page"] is True and rule["report"] is None, rule
            else:
                assert rule["qtypes"] == ["A", "AAAA"], rule
            rules.append(Rule("deny" if rule["action"] == "deny" else "exempt", hosts, frozenset(rule["clients"])))
        return rules

    @classmethod
    def hard_denies(cls, conn):
        return [rule for rule in cls._rules(conn) if rule.get("report") == dns_rules.HARD_DENY_REASON]


def _rules(conn, entry):
    db.set_setting(conn, "local_network", "")
    return Policy.player_rules(conn, entry)


def _denied(rules, ip):
    """The host names the deny rules name for `ip`."""
    return set().union(*(rule.hosts for rule in rules if rule.action == "deny" and ip in rule.clients))


def _exempt(rules, ip):
    return [rule for rule in rules if rule.action == "exempt" and ip in rule.clients]


def test_the_facts_are_exact_host_names_and_the_player_is_not_one_of_the_sites(entry):
    embed = entry.embed
    for host in (embed.host, *embed.site_hosts, *embed.blocking_hosts):
        assert host == host.lower() and "*" not in host and not host.startswith(".")
    assert embed.host not in embed.site_hosts
    assert embed.blocking_hosts, "an empty list would never find the service blocked"


def test_nothing_while_the_household_switch_is_off(conn, entry):
    _switch_on(conn, entry, _device(conn, "192.168.1.200"))
    assert _rules(conn, entry) == []


def test_nothing_for_a_person_who_is_not_switched_on(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _device(conn, "192.168.1.200")
    assert _rules(conn, entry) == []


def test_a_switched_on_persons_checked_device_is_denied_exactly_the_sites(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _switch_on(conn, entry, _device(conn, "192.168.1.200"))
    rules = _rules(conn, entry)
    assert _denied(rules, "192.168.1.200") == set(entry.embed.site_hosts)
    assert len(_exempt(rules, "192.168.1.200")) == int(entry.embed.safe_search_exempt)


def test_a_device_the_proxy_cannot_check_is_denied_the_player_too(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _switch_on(conn, entry, _device(conn, "192.168.1.201", bump=False))
    rules = _rules(conn, entry)
    assert _denied(rules, "192.168.1.201") == {*entry.embed.site_hosts, entry.embed.host}
    assert _exempt(rules, "192.168.1.201") == []


@pytest.mark.parametrize("which", [0, -1], ids=["first blocking host", "last blocking host"])
def test_a_category_blocking_the_service_denies_the_player_too(conn, entry, which):
    db.set_setting(conn, entry.enabled_setting, "1")
    uid = _device(conn, "192.168.1.202")
    _switch_on(conn, entry, uid)
    host = entry.embed.blocking_hosts[which]
    cid = conn.execute("INSERT INTO categories (name, created_at) VALUES ('Video', ?)", (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
                 (cid, host.replace(".", "\\."), db.now_iso()))
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (cid, uid))
    rules = _rules(conn, entry)
    assert entry.embed.host in _denied(rules, "192.168.1.202")
    assert _exempt(rules, "192.168.1.202") == []


def test_the_players_domain_row_never_gets_the_bump_hard_deny(conn, entry):
    db.set_setting(conn, entry.enabled_setting, "1")
    _switch_on(conn, entry, _device(conn, "192.168.1.203", bump=False))
    conn.execute("INSERT INTO domains (pattern, mode, kind, is_global, protected, created_at) "
                 "VALUES (?, 'bump', 'generic', 1, 1, ?)", (entry.embed.domain_pattern, db.now_iso()))
    db.set_setting(conn, "local_network", "")
    assert Policy.hard_denies(conn) == []
