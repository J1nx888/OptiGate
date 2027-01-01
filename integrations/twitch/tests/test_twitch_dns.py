"""Twitch's DNS rules, step B6 of internal #152: the exact policy.json rules
the registry entry's facts produce for a switched-on person and none for
anyone else. There is no Twitch DNS code: the shared builder
(controller/dns_rules.py EmbeddedPlayerRules) reads the
registry, and tests/test_embedded_player_dns.py checks the contract for
every integration. This pins what Twitch's facts come to."""
from __future__ import annotations

from datetime import datetime, timezone

import db
import dns_rules
import identity
import integration_registry as registry
import integration_switch as switch

TWITCH = "twitch"
SITES = ["clips.twitch.tv", "embed.twitch.tv", "irc-ws.chat.twitch.tv", "irc.chat.twitch.tv", "m.twitch.tv",
         "twitch.tv", "www.twitch.tv"]


def _person(conn, name, ip, *, bump=True, switched_on=True):
    user_id = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                           "VALUES (?, ?, 'x', ?)", (name, name.title(), db.now_iso())).lastrowid
    mac = f"aa:bb:cc:dd:06:{ip.rsplit('.', 1)[1]:0>2}"
    conn.execute("INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
                 "VALUES (?, ?, ?, ?, 1, ?)", (mac, name, user_id, int(bump), db.now_iso()))
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    if switched_on:
        with db.transaction(conn):
            switch.set_person(conn, TWITCH, user_id, True)
    return user_id


def _rules(conn):
    db.set_setting(conn, "local_network", "")
    devices = dns_rules.EligibleDevices.load(conn)
    rules = dns_rules.EmbeddedPlayerRules(conn, devices, datetime.now(timezone.utc), (registry.get(TWITCH),)).rules()
    return [rule.to_json() for rule in rules]


def test_the_rules_for_switched_on_people_and_nothing_for_anyone_else(conn):
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
    _person(conn, "kid", "192.168.1.200")
    _person(conn, "sib", "192.168.1.201")
    _person(conn, "old", "192.168.1.202", bump=False)  # the proxy can't check it: no player either
    _person(conn, "parent", "192.168.1.203", switched_on=False)
    assert _rules(conn) == [
        {"action": "deny", "match": {"exact": SITES}, "clients": ["192.168.1.200", "192.168.1.201"],
         "block_page": True, "report": None},
        {"action": "deny", "match": {"exact": sorted(SITES + ["player.twitch.tv"])}, "clients": ["192.168.1.202"],
         "block_page": True, "report": None},
    ]


def test_switched_off_for_the_household_there_are_no_rules(conn):
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
    _person(conn, "kid", "192.168.1.200")
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, False)
    assert _rules(conn) == []


def test_what_the_player_needs_is_never_named(conn):
    """The player host for a checked device, its API, playlists, video,
    pictures and live notifications (capture C4, C5)."""
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
    _person(conn, "kid", "192.168.1.200")
    names = [name for rule in _rules(conn) for name in rule["match"]["exact"]]
    for host in ("player", "gql", "usher", "ttvnw", "live-video", "jtvnw", "hermes", "assets"):
        assert not any(host in name for name in names), host
