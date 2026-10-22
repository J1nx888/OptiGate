"""controller/adguard_sync.py and the YouTube integration's DNS side: the
embed host is excluded from the bump hard-deny; nothing is emitted while
the household switch is off or for people who aren't switched on; a
switched-on person's devices get exact-host rules that never name a
YouTube Kids host; and a category, schedule or domain block on youtube.com
takes the embedded player away too."""
from __future__ import annotations

import itertools
from datetime import datetime, timezone

import pytest

import adguard_sync
import db
import yt_block
import yt_policy

_n = itertools.count(1)
BLOCK = "192.168.1.254"
SITES = "/(?i)^(?:youtube\\.com|www\\.youtube\\.com|m\\.youtube\\.com"
MONDAY_10 = datetime(2026, 10, 5, 10, 0, tzinfo=timezone.utc)   # a Monday, 10:00 UTC
MONDAY_20 = datetime(2026, 10, 5, 20, 0, tzinfo=timezone.utc)


def _on(conn):
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")


def _device(conn, ip, *, enabled=True, bump=True, ignored=False, with_user=True, device_stage=None):
    uid = None
    if with_user:
        uid = conn.execute(
            "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
            "VALUES (?, 'K', 'x', ?, ?)",
            (f"kid{next(_n)}", "curated" if enabled else None, db.now_iso()),
        ).lastrowid
    mac = f"aa:bb:cc:dd:02:{next(_n):02x}"
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, youtube_stage, bump_enabled, ignored, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (mac, uid, device_stage, int(bump), int(ignored), db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, ?, ?, ?, ?, 'active_scan', 1)",
        (did, mac, ip, db.now_iso(), db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()


def _category(conn, name, *, is_global=0, pattern="youtube\\.com"):
    cid = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, ?)", (name, is_global, db.now_iso())
    ).lastrowid
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (cid, pattern, db.now_iso()),
    )
    return cid


def test_the_embed_domain_never_gets_a_bump_hard_deny_but_other_bump_domains_still_do(conn):
    yt_policy.ensure_embed_domain(conn)
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES ('crunchyroll\\.com', 'bump', 'crunchyroll', 1, ?)",
        (db.now_iso(),),
    )
    _device(conn, "192.168.1.200", enabled=False, bump=False)
    rules = adguard_sync.build_rules(conn)
    assert len(rules) == 1 and "crunchyroll" in rules[0]
    assert not any("nocookie" in r for r in rules)


def test_nothing_while_the_household_switch_is_off_even_for_a_switched_on_person(conn):
    _device(conn, "192.168.1.200")
    assert adguard_sync.build_youtube_stage_rules(conn) == []


def test_nothing_for_people_who_are_not_switched_on_or_devices_without_a_person(conn):
    _on(conn)
    _device(conn, "192.168.1.200", enabled=False)
    _device(conn, "192.168.1.201", with_user=False, device_stage="curated")  # shared device: out of scope
    assert adguard_sync.build_youtube_stage_rules(conn) == []


@pytest.mark.parametrize("bump,has_embed", [(True, False), (False, True)])
def test_a_switched_on_persons_device_is_denied_exactly_youtubes_hosts(conn, bump, has_embed):
    _on(conn)
    _device(conn, "192.168.1.200", bump=bump)
    db.set_setting(conn, "local_network", "")
    rules = adguard_sync.build_youtube_stage_rules(conn, BLOCK)
    assert len([r for r in rules if not r.startswith("@@")]) == 1
    rule = rules[0]
    assert rule.startswith(SITES)
    assert ("youtube\\-nocookie" in rule) is has_embed
    assert rule.endswith(f"/$client=192.168.1.200,dnsrewrite=NOERROR;A;{BLOCK}")
    # Only YouTube itself: YouTube Kids and the apps' hosts are never named.
    for never in ("youtubekids", "youtubei", "s\\.youtube", "googleapis"):
        assert never not in rule


def test_a_legacy_stage_value_is_treated_as_not_switched_on(conn):
    _on(conn)
    _device(conn, "192.168.1.200")
    conn.execute("UPDATE users SET youtube_stage = 'kids'")
    assert adguard_sync.build_youtube_stage_rules(conn) == []


def test_bump_eligibility_needs_an_authenticated_device(conn):
    _on(conn)
    _device(conn, "192.168.1.200")
    conn.execute("UPDATE devices SET is_authenticated = 0")
    rule = adguard_sync.build_youtube_stage_rules(conn)[0]
    assert "nocookie" in rule, "a not-yet-authenticated device isn't in bump_v4, so it gets no embed check"


def test_ignored_devices_get_nothing(conn):
    _on(conn)
    _device(conn, "192.168.1.201", ignored=True)
    assert adguard_sync.build_youtube_stage_rules(conn) == []


def test_devices_needing_the_same_hosts_share_one_rule(conn):
    _on(conn)
    _device(conn, "192.168.1.200")
    _device(conn, "192.168.1.201")
    rules = adguard_sync.build_youtube_stage_rules(conn)
    assert len(rules) == 2, "one deny rule and one safe-search exemption, each naming both devices"
    assert all("$client=192.168.1.200|192.168.1.201" in r for r in rules)


def test_stage_rules_survive_the_managed_block_merge(conn):
    _on(conn)
    _device(conn, "192.168.1.200")
    rules = adguard_sync.build_youtube_stage_rules(conn, BLOCK)
    assert adguard_sync._merge_duplicate_domain_rules(rules + rules) == rules


def test_sync_writes_the_rules_into_the_managed_block(conn, monkeypatch):
    _on(conn)
    _device(conn, "192.168.1.200")
    written = {}
    monkeypatch.setattr(adguard_sync.adguard_client, "get_custom_rules", lambda *a, **k: [])
    monkeypatch.setattr(adguard_sync.adguard_client, "set_custom_rules", lambda *a, **k: written.setdefault("rules", a[3]))
    adguard_sync._sync_custom_rules(conn, "http://adguard", "u", "p", None)
    assert any(r.startswith(SITES) for r in written["rules"])


# ---- approved videos play even with AdGuard's safe search on ----

EXEMPT = "@@/(?i)^www\\.youtube\\-nocookie\\.com$/$client="


def test_a_device_the_watch_page_plays_on_is_exempt_from_safe_search_for_the_player_host(conn):
    _on(conn)
    _device(conn, "192.168.1.200")
    rules = adguard_sync.build_youtube_stage_rules(conn, BLOCK)
    # Address lookups only: an untyped allow rule would cancel the
    # HTTPS-record strip the proxy needs for this bump domain.
    assert rules[1] == EXEMPT + "192.168.1.200,dnstype=A|AAAA"
    assert adguard_sync._split_rule(rules[1]) == (
        True, "(?i)^www\\.youtube\\-nocookie\\.com$", ("192.168.1.200",), "dnstype=A|AAAA"
    )


def test_no_exemption_where_the_player_is_denied_or_the_person_is_not_switched_on(conn):
    _on(conn)
    _device(conn, "192.168.1.200", bump=False)                 # no proxy check possible: player denied
    _device(conn, "192.168.1.201", enabled=False)              # not switched on: keeps safe search as is
    blocked = _device(conn, "192.168.1.202")
    cid = _category(conn, "Video")
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (cid, blocked["user_id"]))
    assert not any(r.startswith("@@") for r in adguard_sync.build_youtube_stage_rules(conn, BLOCK))


def test_a_category_blocking_only_the_player_host_counts_as_blocked(conn):
    _on(conn)
    device = _device(conn, "192.168.1.200")
    cid = _category(conn, "Embeds", pattern="youtube-nocookie\\.com")
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (cid, device["user_id"]))
    assert yt_block.youtube_blocked_now(conn, device) is True
    rules = adguard_sync.build_youtube_stage_rules(conn, BLOCK)
    assert len(rules) == 1 and "nocookie" in rules[0] and not rules[0].startswith("@@")


def test_no_exemption_while_the_household_switch_is_off(conn):
    _device(conn, "192.168.1.200")
    assert adguard_sync.build_youtube_stage_rules(conn, BLOCK) == []


# ---- "if youtube.com is blocked right now, the Watch page is too" ----

def test_a_category_blocking_youtube_for_the_person_takes_the_player_away(conn):
    _on(conn)
    device = _device(conn, "192.168.1.200")
    assert yt_block.youtube_blocked_now(conn, device) is False
    assert "nocookie" not in adguard_sync.build_youtube_stage_rules(conn)[0]
    cid = _category(conn, "Video")
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (cid, device["user_id"]))
    assert yt_block.youtube_blocked_now(conn, device) is True
    assert yt_block.block_reason(conn, device) == ("category", "Video")
    assert "nocookie" in adguard_sync.build_youtube_stage_rules(conn)[0]


def test_a_category_that_does_not_list_youtube_changes_nothing(conn):
    _on(conn)
    device = _device(conn, "192.168.1.200")
    _category(conn, "Games", is_global=1, pattern="roblox\\.com")
    assert yt_block.youtube_blocked_now(conn, device) is False


def test_a_schedule_blocks_the_player_only_while_it_is_active(conn):
    _on(conn)
    device = _device(conn, "192.168.1.200")
    cid = _category(conn, "Video")
    sid = conn.execute(
        "INSERT INTO schedules (name, time_zone, created_at) VALUES ('School', 'UTC', ?)", (db.now_iso(),)
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, 'mon,tue,wed,thu,fri', '08:00', '15:00')", (sid,),
    )
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (sid, cid))
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (sid, device["user_id"]))
    assert yt_block.youtube_blocked_now(conn, device, MONDAY_10) is True
    assert yt_block.youtube_blocked_now(conn, device, MONDAY_20) is False
    assert yt_block.block_reason(conn, device, MONDAY_10) == ("schedule", "School")
    assert yt_block.block_reason(conn, device, MONDAY_20) is None
    assert "nocookie" in adguard_sync.build_youtube_stage_rules(conn, now=MONDAY_10)[0]
    assert "nocookie" not in adguard_sync.build_youtube_stage_rules(conn, now=MONDAY_20)[0]


def test_a_category_override_lifts_the_block(conn):
    _on(conn)
    device = _device(conn, "192.168.1.200")
    cid = _category(conn, "Video", is_global=1)
    assert yt_block.youtube_blocked_now(conn, device) is True
    conn.execute(
        "INSERT INTO category_overrides (category_id, pattern, created_at) VALUES (?, 'youtube\\.com', ?)",
        (cid, db.now_iso()),
    )
    assert yt_block.youtube_blocked_now(conn, device) is False


def test_youtube_as_a_managed_domain_the_device_is_not_assigned_blocks_too(conn):
    _on(conn)
    device = _device(conn, "192.168.1.200")
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES ('youtube\\.com', 'splice', 'generic', 0, ?)",
        (db.now_iso(),),
    )
    assert yt_block.youtube_blocked_now(conn, device) is True
    assert yt_block.block_reason(conn, device) == ("domain", "")
    conn.execute("UPDATE domains SET is_global = 1 WHERE pattern = 'youtube\\.com'")
    assert yt_block.youtube_blocked_now(conn, device) is False
