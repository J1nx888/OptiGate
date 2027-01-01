"""Categories that block Twitch (internal #152, design "Categories that block
it"): a parent unticks a broad category that carries Twitch (Social
Media, Entertainment) and it stops blocking Twitch's own entries for the
people Twitch is switched on for, while the category named for Twitch,
everything else in the broad one, and everyone else are unaffected. The
Watch page's check, the DNS policy (a category's exceptions, and the bypass
a large list yields to) and the Kids Dashboard's site check must agree."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
import identity
import integration_registry as registry
import integration_switch as switch
import matching
from compiled_policy import CompiledPolicy
from integration_categories import CategoryScope
from services.kid_home import KidDevice, SiteCheck
from site_policy import SitePolicy

from og_integrations.twitch import admin
from og_integrations.twitch.decision import BLOCKED_NOW, StreamPolicy

TWITCH = "twitch"
KID_IP, SIB_IP, OLD_IP = "192.168.1.200", "192.168.1.201", "192.168.1.202"
TWITCH_ENTRIES = (r"twitch\.tv", r"www\.twitch\.tv", r"gql\.twitch\.tv", r"ttvnw\.net", r"jtvnw\.net",
                  r"twitchcdn\.net")
# Not Twitch's own: a look-alike and the rest of the category.
OTHERS = (r"twitchindoor\.best", r"instagram\.com")


def _person(conn, name, ip, *, switched_on=True, bump=True):
    user_id = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                           "VALUES (?, ?, 'x', ?)", (name, name.title(), db.now_iso())).lastrowid
    mac = f"aa:bb:cc:dd:07:{ip.rsplit('.', 1)[1]:0>2}"
    conn.execute("INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
                 "VALUES (?, ?, ?, ?, 1, ?)", (mac, name, user_id, int(bump), db.now_iso()))
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    if switched_on:
        with db.transaction(conn):
            switch.set_person(conn, TWITCH, user_id, True)
    return user_id


def _category(conn, name, patterns, *, everyone=False, users=()):
    category_id = conn.execute("INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, ?)",
                               (name, int(everyone), db.now_iso())).lastrowid
    conn.executemany("INSERT INTO category_domains (category_id, pattern, source, created_at) "
                     "VALUES (?, ?, 'subscription', ?)", [(category_id, p, db.now_iso()) for p in patterns])
    conn.executemany("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)",
                     [(category_id, u) for u in users])
    return category_id


@pytest.fixture
def home(conn):
    db.set_setting(conn, "local_network", "")
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
    kid = _person(conn, "kid", KID_IP)
    sib = _person(conn, "sib", SIB_IP, switched_on=False)
    old = _person(conn, "old", OLD_IP, bump=False)
    social = _category(conn, "Social Media", TWITCH_ENTRIES + OTHERS, users=(kid, sib, old))
    twitch_cat = _category(conn, "Twitch", (r"twitch\.tv", r"ttvnw\.net"))
    conn.commit()
    return {"kid": kid, "sib": sib, "old": old, "social": social, "twitch": twitch_cat}


def _device(conn, ip):
    return conn.execute("SELECT d.* FROM devices d JOIN device_bindings b ON b.device_id = d.id "
                        "WHERE b.ipv4_address = ? AND b.active = 1", (ip,)).fetchone()


def _scope(conn):
    return CategoryScope(conn, registry.get(TWITCH))


def _blocked(conn, ip, host):
    found = SitePolicy(conn).block(_device(conn, ip), host, scope=_scope(conn))
    return None if found is None else found.name


def _untick(conn, *ids):
    admin.set_categories(conn, set(ids))


def _policy(conn, tmp_path):
    return CompiledPolicy(conn, tmp_path, datetime.now(timezone.utc))


# ---- the Watch page's "blocked right now" ----

def test_nothing_changes_until_a_category_is_unticked(home, conn):
    assert _blocked(conn, KID_IP, "player.twitch.tv") == "Social Media"
    decision = StreamPolicy(conn).decide(_device(conn, KID_IP), "1")
    assert (decision.allowed, decision.reason, decision.blocked_by) == (False, BLOCKED_NOW,
                                                                         ("category", "Social Media"))


def test_unticked_it_stops_blocking_twitch_for_the_switched_on_person_only(home, conn):
    _untick(conn, home["social"])
    for host in ("www.twitch.tv", "player.twitch.tv", "gql.twitch.tv", "video-weaver.fra02.hls.ttvnw.net"):
        assert _blocked(conn, KID_IP, host) is None, host
    # The rest of Social Media, a look-alike, and everyone else: unchanged.
    assert _blocked(conn, KID_IP, "instagram.com") == "Social Media"
    assert _blocked(conn, KID_IP, "twitchindoor.best") == "Social Media"
    assert _blocked(conn, SIB_IP, "player.twitch.tv") == "Social Media"
    # A device the proxy can't check can't play, so nothing is lifted.
    assert _blocked(conn, OLD_IP, "player.twitch.tv") == "Social Media"
    assert StreamPolicy(conn).decide(_device(conn, KID_IP), "1").reason != BLOCKED_NOW


def test_the_twitch_category_still_blocks_when_it_applies(home, conn):
    _untick(conn, home["social"])
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (home["twitch"], home["kid"]))
    assert _blocked(conn, KID_IP, "player.twitch.tv") == "Twitch"


def test_the_household_switch_off_lifts_nothing(home, conn):
    _untick(conn, home["social"])
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, False)
    assert _blocked(conn, KID_IP, "player.twitch.tv") == "Social Media"


# ---- DNS: the policy's decisions ----

def test_the_categories_leave_the_kid_out_of_twitchs_entries_only_and_agree_with_the_check(home, conn, tmp_path):
    _untick(conn, home["social"])
    policy = _policy(conn, tmp_path)
    hosts = ("www.twitch.tv", "player.twitch.tv", "gql.twitch.tv", "usher.ttvnw.net", "static-cdn.jtvnw.net",
             "k.twitchcdn.net", "instagram.com", "twitchindoor.best")
    for ip in (KID_IP, SIB_IP, OLD_IP):
        for host in hosts:
            assert policy.category_blocks(ip, host) == (_blocked(conn, ip, host) is not None), (ip, host)
    assert not policy.blocks(KID_IP, "player.twitch.tv")
    assert policy.blocks(KID_IP, "instagram.com")


def test_the_site_stays_denied_by_the_integration(home, conn, tmp_path):
    _untick(conn, home["social"])
    policy = _policy(conn, tmp_path)
    for host in ("twitch.tv", "www.twitch.tv", "m.twitch.tv"):
        assert policy.blocks(KID_IP, host), host
    assert not policy.blocks(KID_IP, "player.twitch.tv")


def test_with_the_twitch_category_on_the_policy_denies_the_kid_again(home, conn, tmp_path):
    _untick(conn, home["social"])
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (home["twitch"], home["kid"]))
    policy = _policy(conn, tmp_path)
    assert policy.blocks(KID_IP, "player.twitch.tv")
    assert policy.blocks(KID_IP, "usher.ttvnw.net")


# ---- DNS: a category over the size limit (it yields to a bypass) ----

@pytest.fixture
def large(home, conn, monkeypatch):
    """Social Media over the size limit and on for everyone, as on a real install."""
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 3)
    conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (home["social"],))
    return home


def test_a_large_list_yields_to_the_players_hosts_only(large, conn, tmp_path):
    _untick(conn, large["social"])
    policy = _policy(conn, tmp_path)
    for host in ("player.twitch.tv", "gql.twitch.tv", "assets.twitch.tv", "usher.ttvnw.net",
                 "video-weaver.fra02.hls.ttvnw.net", "static-cdn.jtvnw.net", "k.twitchcdn.net"):
        assert policy.decide(KID_IP, host)["kind"] == "bypass", host
        assert policy.blocks(SIB_IP, host), host
    for host in registry.get(TWITCH).embed.site_hosts + ("passport.twitch.tv", "instagram.com"):
        assert policy.blocks(KID_IP, host), host


# ---- DNS: the Technitium policy (controller/dns_rules.py, policy.json) ----

def _policy_categories(conn):
    import dns_rules
    import dns_sets
    from datetime import datetime, timezone

    devices = dns_rules.EligibleDevices.load(conn)
    rules = dns_rules.CategoryRules(
        conn, devices, datetime.now(timezone.utc), lambda cid: dns_sets.CategoryEntries.read(conn, cid),
    ).rules()
    return {rule.name: {e.key: e.clients for e in rule.exceptions} for rule in rules}


def _policy_bypasses(conn, max_domains):
    import dns_rules
    from datetime import datetime, timezone

    devices = dns_rules.EligibleDevices.load(conn)
    rules = dns_rules.CategoryScopeBypassRules(conn, devices, datetime.now(timezone.utc), max_domains).rules()
    return [rule.to_json() for rule in rules]


def test_the_policy_spares_the_kid_twitchs_entries_only_once_unticked(home, conn):
    assert _policy_categories(conn)["Social Media"] == {}
    _untick(conn, home["social"])
    spared = _policy_categories(conn)["Social Media"]
    assert spared == {key: (KID_IP,) for key in
                      ("twitch.tv", "www.twitch.tv", "gql.twitch.tv", "ttvnw.net", "jtvnw.net", "twitchcdn.net")}


def test_a_large_list_yields_to_a_bypass_of_the_players_hosts_only_in_the_policy(large, conn):
    assert _policy_bypasses(conn, 3) == []
    _untick(conn, large["social"])

    assert _policy_categories(conn)["Social Media"] == {}, "a large list is lifted by the bypass, not exceptions"
    bypasses = _policy_bypasses(conn, 3)
    assert bypasses and all(
        b["action"] == "bypass" and b["clients"] == [KID_IP] and b["qtypes"] == ["A", "AAAA"] for b in bypasses
    ), bypasses
    assert {b["match"]["suffix"] for b in bypasses} == set(registry.get(TWITCH).embed.playback_hosts)


def test_the_policy_spares_only_devices_the_category_applies_to(home, conn):
    conn.execute("DELETE FROM category_users WHERE category_id = ? AND user_id = ?", (home["social"], home["kid"]))
    _untick(conn, home["social"])
    assert _policy_categories(conn)["Social Media"] == {}, "the kid is lifted, but Social Media doesn't block them"


def test_a_small_unticked_category_gets_no_bypass_only_exceptions(home, conn):
    conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (home["social"],))
    _untick(conn, home["social"])
    assert _policy_bypasses(conn, None) == []
    assert _policy_categories(conn)["Social Media"]


def test_the_policy_file_carries_the_bypasses(large, conn):
    import dns_policy

    _untick(conn, large["social"])
    policy = dns_policy.PolicyCompiler(conn, None).compile(datetime.now(timezone.utc))
    bypassed = {r["match"].get("suffix") for r in policy["rules"]
                if r["action"] == "bypass" and r["clients"] == [KID_IP] and r["qtypes"] == ["A", "AAAA"]}
    assert set(registry.get(TWITCH).embed.playback_hosts) <= bypassed


def test_no_policy_bypass_while_the_twitch_category_applies_or_the_list_is_off(large, conn):
    _untick(conn, large["social"])
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)",
                 (large["twitch"], large["kid"]))
    assert _policy_bypasses(conn, 3) == []
    conn.execute("DELETE FROM category_users WHERE category_id = ?", (large["twitch"],))
    conn.execute("UPDATE categories SET is_global = 0 WHERE id = ?", (large["social"],))
    conn.execute("DELETE FROM category_users WHERE category_id = ?", (large["social"],))
    assert _policy_bypasses(conn, 3) == []


def test_a_large_list_blocked_only_for_the_kid_gives_the_kid_the_bypass(large, conn, tmp_path):
    """Any size can be scoped since AdGuard was removed (16b): the bypass follows the devices the large list
    applies to, as CategoryRules blocks it for them."""
    _untick(conn, large["social"])
    conn.execute("UPDATE categories SET is_global = 0 WHERE id = ?", (large["social"],))
    conn.execute("DELETE FROM category_users WHERE category_id = ? AND user_id != ?",
                 (large["social"], large["kid"]))
    assert {b["clients"][0] for b in _policy_bypasses(conn, 3)} == {KID_IP}
    policy = _policy(conn, tmp_path)
    assert policy.decide(KID_IP, "player.twitch.tv")["kind"] == "bypass"
    assert policy.blocks(KID_IP, "instagram.com")
    assert not policy.blocks(SIB_IP, "instagram.com")

    conn.execute("UPDATE category_users SET user_id = ? WHERE category_id = ?", (large["sib"], large["social"]))
    assert _policy_bypasses(conn, 3) == [], "the list no longer applies to the kid"



def test_a_large_list_on_the_kids_schedule_gives_the_bypass_only_while_it_applies(large, conn):
    """Through a per-person schedule on now, as CategoryApplicability decides; an override to another
    schedule turns School off for the kid, and with it the list and the bypass."""
    _untick(conn, large["social"])
    conn.execute("UPDATE categories SET is_global = 0 WHERE id = ?", (large["social"],))
    conn.execute("DELETE FROM category_users WHERE category_id = ?", (large["social"],))
    assert _policy_bypasses(conn, 3) == []
    school = conn.execute("INSERT INTO schedules (name, time_zone, created_at) VALUES ('School', 'UTC', ?)",
                          (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
                 "VALUES (?, 'mon,tue,wed,thu,fri,sat,sun', '00:00', '00:00')", (school,))  # all day, every day
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (school, large["kid"]))
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, large["social"]))
    assert {b["clients"][0] for b in _policy_bypasses(conn, 3)} == {KID_IP}

    until = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    free = conn.execute("INSERT INTO schedules (name, time_zone, created_at) VALUES ('Free time', 'UTC', ?)",
                        (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                 (free, large["kid"], db.now_iso(), until))
    assert _policy_bypasses(conn, 3) == []

# ---- the admin page ----

def test_the_page_lists_the_categories_that_carry_twitch_and_which_block(home, conn):
    _category(conn, "Gambling", (r"twitchcasinoca\.com",))
    _untick(conn, home["social"])
    assert admin.view(conn)["categories"] == [
        {"id": home["social"], "name": "Social Media", "blocks": False},
        {"id": home["twitch"], "name": "Twitch", "blocks": True},
    ]


def test_only_a_category_that_carries_twitch_can_be_unticked(home, conn):
    other = _category(conn, "Gambling", (r"twitchcasinoca\.com",))
    with pytest.raises(Exception) as caught:
        admin.set_categories(conn, {other})
    assert getattr(caught.value, "code", "") == "twitch.categories.unknown"
    assert _scope(conn).skipped() == frozenset()


def test_a_damaged_setting_unticks_nothing(home, conn):
    db.set_setting(conn, "tw_category_skips", "not json")
    assert _blocked(conn, KID_IP, "player.twitch.tv") == "Social Media"


def test_the_choice_is_in_a_backup():
    from og_integrations.twitch import backup
    assert "tw_category_skips" in backup.SETTINGS


# ---- the Kids Dashboard's site check ----

def test_the_kids_dashboard_says_watch_it_on_the_watch_page(home, conn):
    _untick(conn, home["social"])
    answer = SiteCheck(conn, KidDevice.at(conn, KID_IP)).check("twitch.tv")
    assert answer["verdict"] == "watch_page"
    answer = SiteCheck(conn, KidDevice.at(conn, SIB_IP)).check("twitch.tv")
    assert answer["verdict"] == "blocked"
