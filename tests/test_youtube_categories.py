"""Categories that block YouTube on the Watch page: as for any integration watched on the Watch page
(common/integration_categories.py), a parent
unticks a category that carries YouTube's domains (the YouTube blocked service, a broad list) on
Integrations > YouTube, and it stops blocking YouTube's own domains for the people YouTube is switched on for, so
the Watch page plays. Everything else in it (YouTube Kids included), and everyone else, stays blocked."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import backup
import db
import dns_rules
import dns_sets
import identity
import integration_registry as registry
import yt_block
from integration_categories import CategoryScope
from services import youtube
from services.result import ServiceError
from site_policy import SitePolicy

KID_IP, SIB_IP = "192.168.1.200", "192.168.1.201"
YOUTUBE_ENTRIES = (r"youtube\.com", r"youtube\-nocookie\.com", r"googlevideo\.com", r"ytimg\.com", r"youtubekids\.com")
NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def _person(conn, name, ip, *, switched_on):
    user_id = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                           "VALUES (?, ?, 'x', ?)", (name, name.title(), db.now_iso())).lastrowid
    mac = f"aa:bb:cc:dd:08:{ip.rsplit('.', 1)[1]:0>2}"
    conn.execute("INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
                 "VALUES (?, ?, ?, 1, 1, ?)", (mac, name, user_id, db.now_iso()))
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    if switched_on:
        conn.execute("UPDATE users SET youtube_stage = 'curated' WHERE id = ?", (user_id,))
    return user_id


@pytest.fixture
def home(conn):
    db.set_setting(conn, "local_network", "")
    db.set_setting(conn, registry.get(registry.YOUTUBE).enabled_setting, "1")
    kid = _person(conn, "kid", KID_IP, switched_on=True)
    _person(conn, "sib", SIB_IP, switched_on=False)
    service = conn.execute("INSERT INTO categories (name, is_global, service_id, created_at) "
                           "VALUES ('YouTube', 1, 'youtube', ?)", (db.now_iso(),)).lastrowid
    conn.executemany("INSERT INTO category_domains (category_id, pattern, source, created_at) "
                     "VALUES (?, ?, 'subscription', ?)", [(service, p, db.now_iso()) for p in YOUTUBE_ENTRIES])
    conn.commit()
    return {"kid": kid, "service": service}


def _device(conn, ip):
    return conn.execute("SELECT d.* FROM devices d JOIN device_bindings b ON b.device_id = d.id "
                        "WHERE b.ipv4_address = ? AND b.active = 1", (ip,)).fetchone()


def _blocked(conn, ip, host):
    found = SitePolicy(conn).block(_device(conn, ip), host, scope=CategoryScope(conn, registry.get(registry.YOUTUBE)))
    return None if found is None else found.name


def _service_rule(conn, category_id):
    def lists(cid):
        return dns_sets.CategoryEntries.read(conn, cid)

    rules = dns_rules.CategoryRules(conn, dns_rules.EligibleDevices.load(conn), NOW, lists).rules()
    return next(rule for rule in rules if rule.category_id == category_id)


def test_the_youtube_service_blocks_the_watch_page_until_it_is_unticked(home, conn):
    assert yt_block.block_reason(conn, _device(conn, KID_IP)) == ("category", "YouTube")

    youtube.set_categories(conn, {home["service"]})

    assert yt_block.block_reason(conn, _device(conn, KID_IP)) is None
    for host in ("www.youtube-nocookie.com", "rr1---sn-abc.googlevideo.com", "i.ytimg.com"):
        assert _blocked(conn, KID_IP, host) is None, host


def test_unticked_it_still_blocks_youtube_kids_and_everyone_not_switched_on(home, conn):
    youtube.set_categories(conn, {home["service"]})

    assert _blocked(conn, KID_IP, "www.youtubekids.com") == "YouTube"
    assert yt_block.block_reason(conn, _device(conn, SIB_IP)) == ("category", "YouTube")


def test_the_policy_spares_the_kid_youtubes_own_entries_only_once_unticked(home, conn):
    assert _service_rule(conn, home["service"]).exceptions == ()

    youtube.set_categories(conn, {home["service"]})

    spared = {e.key: e.clients for e in _service_rule(conn, home["service"]).exceptions}
    assert spared == {key: (KID_IP,) for key in ("youtube.com", "youtube-nocookie.com", "googlevideo.com", "ytimg.com")}


def test_the_player_is_no_longer_denied_once_unticked(home, conn):
    def player_denied():
        rules = dns_rules.EmbeddedPlayerRules(conn, dns_rules.EligibleDevices.load(conn), NOW).rules()
        return any("www.youtube-nocookie.com" in json for json in (str(rule.to_json()) for rule in rules)
                   if "deny" in json and KID_IP in json)

    assert player_denied()
    youtube.set_categories(conn, {home["service"]})
    assert not player_denied()


def test_the_page_lists_the_categories_that_carry_youtube_and_only_those_can_be_unticked(home, conn):
    other = conn.execute("INSERT INTO categories (name, created_at) VALUES ('Games', ?)", (db.now_iso(),)).lastrowid

    assert youtube.view(conn)["categories"] == [{"id": home["service"], "name": "YouTube", "blocks": True}]
    with pytest.raises(ServiceError) as raised:
        youtube.set_categories(conn, {other})
    assert raised.value.code == "youtube.categories.unknown"

    youtube.set_categories(conn, {home["service"]})
    assert youtube.view(conn)["categories"] == [{"id": home["service"], "name": "YouTube", "blocks": False}]


def test_the_choice_is_in_a_backup():
    assert "yt_category_skips" in backup.SETTINGS_ALLOWLIST


def test_the_route_saves_the_choice_and_is_usable_from_an_admin_phone(signed_in, api_app):
    from webapi import remote_policy

    assert signed_in.put("/api/v1/integrations/youtube/categories", json={"unticked": [999]}).status_code == 400
    assert signed_in.put("/api/v1/integrations/youtube/categories", json={"unticked": []}).status_code == 200
    assert "youtube_categories" in remote_policy.remote_ok()
