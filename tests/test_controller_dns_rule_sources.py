"""controller/dns_rules.py's rule sources, case by case: who gets a bump or
splice deny, an ECH strip, an Always Allow bypass and a filter-list free.
Ported when AdGuard was removed: the households of the old rule-text
tests, asserted on the PolicyRule JSON policy.json carries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import dns_rules


def _insert_domain(conn, pattern: str, mode: str = "bump", is_global: bool = True) -> int:
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) "
        "VALUES (?, ?, 'generic', ?, datetime('now'))",
        (pattern, mode, int(is_global)),
    )
    conn.commit()
    return conn.execute("SELECT id FROM domains WHERE pattern = ?", (pattern,)).fetchone()["id"]


def _insert_device_with_binding(
    conn, mac: str, ip: str, *, bump_enabled: bool = False, active: bool = True,
    is_authenticated: bool = True, user_id: int | None = None, group_id: int | None = None,
    ignored: bool = False,
) -> int:
    conn.execute(
        "INSERT INTO devices (mac_address, bump_enabled, is_authenticated, user_id, group_id, ignored, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, datetime('now'))",
        (mac, int(bump_enabled), int(is_authenticated), user_id, group_id, int(ignored)),
    )
    device_id = conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac,)).fetchone()["id"]
    conn.execute(
        "INSERT INTO device_bindings "
        "(device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, ?, ?, datetime('now'), datetime('now'), 'active_scan', ?)",
        (device_id, mac, ip, int(active)),
    )
    conn.commit()
    return device_id


def _insert_group(conn, name: str, *, ignored: bool = False) -> int:
    conn.execute(
        "INSERT INTO groups (name, ignored, created_at) VALUES (?, ?, datetime('now'))", (name, int(ignored)),
    )
    conn.commit()
    return conn.execute("SELECT id FROM groups WHERE name = ?", (name,)).fetchone()["id"]


def _insert_category(conn, name: str, *, is_global: bool = False, subscription_url: str | None = None) -> int:
    conn.execute(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, ?, datetime('now'))",
        (name, subscription_url, int(is_global)),
    )
    conn.commit()
    return conn.execute("SELECT id FROM categories WHERE name = ?", (name,)).fetchone()["id"]


def _insert_category_domains(conn, category_id: int, patterns: list[str], source: str = "manual") -> None:
    conn.executemany(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, ?, datetime('now'))",
        [(category_id, p, source) for p in patterns],
    )
    conn.commit()


def _insert_schedule(
    conn, name: str, *, is_global: bool = False, lockout_all: bool = False,
    days: str = "mon", start: str = "00:00", end: str = "23:59",
) -> int:
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) "
        "VALUES (?, 'UTC', ?, ?, datetime('now'))",
        (name, int(lockout_all), int(is_global)),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, ?, ?, ?)", (schedule_id, days, start, end),
    )
    conn.commit()
    return schedule_id


def _insert_allowlist(conn, pattern: str, *, is_global: bool = False) -> int:
    conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, ?, datetime('now'))",
        (pattern, int(is_global)),
    )
    conn.commit()
    return conn.execute("SELECT id FROM adguard_allowlist WHERE pattern = ?", (pattern,)).fetchone()["id"]


def _json(rules) -> list[dict]:
    return [rule.to_json() for rule in rules]


def _bump(conn) -> list[dict]:
    return _json(dns_rules.DomainDenyRules(conn, dns_rules.EligibleDevices.load(conn), "bump").rules())


def _splice(conn) -> list[dict]:
    return _json(dns_rules.DomainDenyRules(conn, dns_rules.EligibleDevices.load(conn), "splice").rules())


def _ech(conn) -> list[dict]:
    return _json(dns_rules.EchStripRules(dns_rules.EligibleDevices.load(conn)).rules())


def _allow(conn) -> list[dict]:
    return _json(dns_rules.AlwaysAllowRules(conn, dns_rules.EligibleDevices.load(conn)).rules())


def _native_frees(conn, now: datetime) -> list[dict]:
    devices = dns_rules.EligibleDevices.load(conn)
    coverage = dns_rules.CategoryCoverage.load(conn, devices, now)
    return _json(dns_rules.NativeFreeRules(conn, devices, coverage, now).rules())


def _deny(suffix: str, clients: list[str]) -> dict:
    return {"action": "deny", "match": {"suffix": suffix}, "clients": clients, "block_page": True,
            "report": "dns_hard_deny"}


def _strip_every_name(clients: list[str]) -> dict:
    return {"action": "strip_https", "match": {"regex": dns_rules.EVERY_NAME_MATCH_BODY}, "clients": clients}


# ---- Always Allow (AlwaysAllowRules) ----

def test_always_allow_gives_nothing_without_entries(conn):
    assert _allow(conn) == []


def test_a_global_always_allow_entry_is_a_bypass_for_every_client(conn):
    _insert_allowlist(conn, "mobalytics\\.gg", is_global=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.28")

    assert _allow(conn) == [
        {"action": "bypass", "match": {"suffix": "mobalytics.gg"}, "clients": None, "qtypes": None},
    ]


def test_an_always_allow_entry_granted_to_one_device_is_a_bypass_for_that_device_only(conn):
    allowlist_id = _insert_allowlist(conn, "mobalytics\\.gg")
    device_id = _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.28")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.10")
    conn.execute(
        "INSERT INTO device_adguard_allowlist (device_id, allowlist_id) VALUES (?, ?)", (device_id, allowlist_id),
    )
    conn.commit()

    assert _allow(conn) == [
        {"action": "bypass", "match": {"suffix": "mobalytics.gg"}, "clients": ["192.168.1.28"], "qtypes": None},
    ]


def test_an_always_allow_entry_granted_to_nobody_gives_nothing(conn):
    _insert_allowlist(conn, "mobalytics\\.gg")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10")

    assert _allow(conn) == []


# ---- bump-domain denies (DomainDenyRules, "bump") ----

def test_no_bump_deny_without_bump_domains(conn):
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    assert _bump(conn) == []


def test_no_bump_deny_when_only_a_bump_device_has_an_address(conn):
    _insert_domain(conn, "crunchyroll\\.com")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)

    assert _bump(conn) == []


def test_the_bump_deny_covers_every_device_without_ssl_bump(conn):
    _insert_domain(conn, "crunchyroll\\.com")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.11", bump_enabled=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:03", "192.168.1.12", bump_enabled=True)

    assert _bump(conn) == [_deny("crunchyroll.com", ["192.168.1.10", "192.168.1.11"])]


def test_a_bump_device_not_yet_signed_in_is_still_denied(conn):
    """bump_eligible() needs AUTHENTICATED too: a bump_enabled device that
    hasn't signed in isn't in nftables' bump_v4, so the DNS deny is all that
    keeps it off the whole site."""
    _insert_domain(conn, "crunchyroll\\.com")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:04", "192.168.1.13", bump_enabled=True, is_authenticated=False)

    assert _bump(conn) == [_deny("crunchyroll.com", ["192.168.1.13"])]


def test_every_bump_deny_asks_for_the_block_page_and_is_reported(conn):
    _insert_domain(conn, "crunchyroll\\.com")
    _insert_domain(conn, "example\\.com")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    rules = _bump(conn)

    assert len(rules) == 2
    assert all(rule["block_page"] is True and rule["report"] == "dns_hard_deny" for rule in rules)


def test_an_inactive_binding_adds_no_client(conn):
    _insert_domain(conn, "crunchyroll\\.com")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False, active=False)

    assert _bump(conn) == []


def test_one_bump_deny_per_bump_domain_and_none_for_splice_domains(conn):
    _insert_domain(conn, "crunchyroll\\.com")
    _insert_domain(conn, "some-other-bump-site\\.com")
    _insert_domain(conn, "a-splice-domain\\.com", mode="splice")
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    assert sorted(rule["match"]["suffix"] for rule in _bump(conn)) == ["crunchyroll.com", "some-other-bump-site.com"]


def test_a_bump_device_is_denied_a_bump_domain_nobody_assigned_it(conn):
    """No free pass to every bump domain: the deny checks this domain's own
    assignment, as authz_helper.decide() does after decryption."""
    _insert_domain(conn, "example\\.com", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)

    assert _bump(conn) == [_deny("example.com", ["192.168.1.10"])]


def test_a_bump_device_is_allowed_a_bump_domain_once_assigned(conn):
    domain_id = _insert_domain(conn, "example\\.com", is_global=False)
    device_id = _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)
    conn.execute("INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (device_id, domain_id))
    conn.commit()

    assert _bump(conn) == []


def test_a_device_without_ssl_bump_is_denied_even_a_global_bump_domain(conn):
    """is_global on a bump domain means "assigned to everyone"; it never
    skips the bump-eligibility gate."""
    _insert_domain(conn, "example\\.com", is_global=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    assert _bump(conn) == [_deny("example.com", ["192.168.1.10"])]


def test_an_integrations_site_row_gets_no_household_bump_deny(conn, monkeypatch):
    """A site an integration owns is decrypted for its people only; the
    household-wide deny for devices without SSL-Bump would reach everyone
    else on the network (internal #140, A2). The integration decides its own DNS."""
    from test_integration_registry import _with_example_site

    _with_example_site(monkeypatch)
    _insert_domain(conn, "chat\\.example\\.com", is_global=True)
    conn.execute("UPDATE domains SET protected = 1")
    _insert_domain(conn, "example\\.com", is_global=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    assert _bump(conn) == [_deny("example.com", ["192.168.1.10"])]


def test_an_ignored_device_gets_no_bump_deny(conn):
    _insert_domain(conn, "example\\.com", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False, ignored=True)

    assert _bump(conn) == []


def test_a_device_in_an_ignored_group_gets_no_bump_deny(conn):
    group_id = _insert_group(conn, "IoT", ignored=True)
    _insert_domain(conn, "example\\.com", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False, group_id=group_id)

    assert _bump(conn) == []


# ---- ECH strip (EchStripRules) ----

def test_no_ech_strip_without_devices(conn):
    assert _ech(conn) == []


def test_a_bump_device_gets_the_ech_strip_for_every_name(conn):
    """No bump domain is needed: an ECH connection to any site is refused by Squid."""
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)

    assert _ech(conn) == [_strip_every_name(["192.168.1.10"])]


def test_one_ech_strip_covers_every_bump_device(conn):
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.11", bump_enabled=True)

    assert _ech(conn) == [_strip_every_name(["192.168.1.10", "192.168.1.11"])]


def test_the_ech_strip_does_not_depend_on_the_domains_page(conn):
    _insert_domain(conn, "crunchyroll\\.com", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)

    assert _ech(conn) == [_strip_every_name(["192.168.1.10"])]


def test_a_device_without_ssl_bump_gets_no_ech_strip(conn):
    """Its traffic never reaches Squid, so withholding the HTTPS record
    would only cost it ECH and HTTP/3."""
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    assert _ech(conn) == []


def test_a_bump_device_not_yet_signed_in_gets_no_ech_strip(conn):
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True, is_authenticated=False)

    assert _ech(conn) == []


def test_an_ignored_device_gets_no_ech_strip(conn):
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True, ignored=True)

    assert _ech(conn) == []


def test_only_the_bump_devices_are_named_when_others_are_about(conn):
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:02", "192.168.1.11", bump_enabled=False)

    assert _ech(conn) == [_strip_every_name(["192.168.1.10"])]


# ---- splice-domain denies (DomainDenyRules, "splice") ----

def test_a_device_with_no_assignment_is_denied_a_splice_domain(conn):
    _insert_domain(conn, "example\\.com", mode="splice", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10")

    assert _splice(conn) == [_deny("example.com", ["192.168.1.10"])]


def test_a_user_assigned_device_is_not_denied_a_splice_domain(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES ('kid1', 'kid1', 'x', datetime('now'))"
    )
    conn.commit()
    user_id = conn.execute("SELECT id FROM users WHERE username = 'kid1'").fetchone()["id"]
    domain_id = _insert_domain(conn, "example\\.com", mode="splice", is_global=False)
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user_id, domain_id))
    conn.commit()
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", user_id=user_id)

    assert _splice(conn) == []


def test_a_group_assigned_device_is_not_denied_a_splice_domain(conn):
    group_id = _insert_group(conn, "TVs")
    domain_id = _insert_domain(conn, "example\\.com", mode="splice", is_global=False)
    conn.execute("INSERT INTO group_domains (group_id, domain_id) VALUES (?, ?)", (group_id, domain_id))
    conn.commit()
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", group_id=group_id)

    assert _splice(conn) == []


def test_global_splice_domains_get_no_deny(conn):
    _insert_domain(conn, "example\\.com", mode="splice", is_global=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10")

    assert _splice(conn) == []


def test_bump_domains_get_no_splice_deny(conn):
    _insert_domain(conn, "crunchyroll\\.com", mode="bump", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10")

    assert _splice(conn) == []


def test_no_splice_deny_without_a_device_address(conn):
    _insert_domain(conn, "example\\.com", mode="splice", is_global=False)

    assert _splice(conn) == []


def test_an_ignored_device_gets_no_splice_deny(conn):
    _insert_domain(conn, "example\\.com", mode="splice", is_global=False)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", ignored=True)

    assert _splice(conn) == []


def test_always_allow_never_lifts_a_curated_splice_site(conn):
    """internal #45: a site with its own Domains row is decided by that row's
    grants alone, the check Squid makes; Always Allow gives it no bypass."""
    _insert_domain(conn, "example\\.com", mode="splice", is_global=False)
    _insert_allowlist(conn, "example\\.com", is_global=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10")

    assert _splice(conn) == [_deny("example.com", ["192.168.1.10"])]
    assert _allow(conn) == []


def test_always_allow_never_lifts_the_bump_deny_for_a_device_without_ssl_bump(conn):
    """internal #41: its tcp/443 never reaches Squid, so resolving the site would
    give it the whole site with no show or page rules."""
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")
    _insert_allowlist(conn, "crunchyroll\\.com", is_global=True)
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.10", bump_enabled=False)

    assert _bump(conn) == [_deny("crunchyroll.com", ["192.168.1.10"])]
    assert _allow(conn) == []


# ---- filter-list frees (NativeFreeRules) ----

NOW_FREE = datetime(2026, 8, 31, 20, 0, tzinfo=timezone.utc)  # a Monday, 20:00: outside School's window


def _log_native_block(conn, host, when=None):
    """A Report row dns_report_sync writes when a filter list blocked `host`."""
    when = when or datetime.now(timezone.utc)
    conn.execute(
        "INSERT INTO access_log (ts, username, domain, path, allowed, reason) VALUES (?, 'x', ?, NULL, 0, "
        "'dns_native_filter_deny')",
        (when.strftime("%Y-%m-%dT%H:%M:%SZ"), host),
    )
    conn.commit()


def _free_time_games(conn):
    """Games (roblox.com) applies to everyone only through School, whose
    window is closed at NOW_FREE, so it gates nobody then."""
    category = _insert_category(conn, "Games")
    _insert_category_domains(conn, category, [r"roblox\.com"])
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:50", "192.168.1.50")
    school = _insert_schedule(conn, "School", is_global=True, days="mon", start="08:00", end="15:00")
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, category))
    conn.commit()


def test_an_unassigned_category_frees_nothing(conn):
    """internal #38: a category assigned to nobody must not lift filter-list
    blocks under its patterns."""
    category = _insert_category(conn, "Vaping")
    _insert_category_domains(conn, category, [r"vape\.example\.com"])
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:10", "192.168.1.20")
    _log_native_block(conn, "cdn.vape.example.com")

    assert _native_frees(conn, datetime.now(timezone.utc)) == []


def test_a_filter_list_block_under_an_idle_category_is_freed_exactly(conn):
    _free_time_games(conn)
    _log_native_block(conn, "ecsv2.roblox.com", NOW_FREE)

    assert _native_frees(conn, NOW_FREE) == [
        {"action": "bypass", "match": {"exact": ["ecsv2.roblox.com"]}, "clients": None, "qtypes": None},
    ]


def test_nothing_is_freed_while_the_category_gates_the_device(conn):
    """The other half of Free Time: inside School's window Games gates everyone, so its filter-list
    blocks stay."""
    _free_time_games(conn)
    _log_native_block(conn, "ecsv2.roblox.com", NOW_FREE)

    assert _native_frees(conn, NOW_FREE.replace(hour=10)) == []


def test_old_filter_list_blocks_are_not_freed(conn):
    _free_time_games(conn)
    _log_native_block(conn, "ecsv2.roblox.com", NOW_FREE - timedelta(days=40))

    assert _native_frees(conn, NOW_FREE) == []


def test_safesearch_and_doh_hosts_are_never_freed(conn):
    """A bypass would skip SafeSearch for the host, or reopen a DoH endpoint
    (internal #38)."""
    category = _insert_category(conn, "Video")
    _insert_category_domains(conn, category, [r"youtube\.com", r"quad9\.net"])
    _insert_device_with_binding(conn, "aa:bb:cc:dd:ee:51", "192.168.1.51")
    school = _insert_schedule(conn, "School", is_global=True, days="mon", start="08:00", end="15:00")
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, category))
    conn.commit()
    for host in ("www.youtube.com", "dns.quad9.net"):
        _log_native_block(conn, host, NOW_FREE)

    assert _native_frees(conn, NOW_FREE) == []


def test_a_host_another_active_category_blocks_stays_blocked(conn):
    """Idle Games covers ecsv2.roblox.com, but an always-on category listing
    the host itself still denies the device, so nothing is freed."""
    _free_time_games(conn)
    trackers = _insert_category(conn, "Trackers", is_global=True)
    _insert_category_domains(conn, trackers, [r"ecsv2\.roblox\.com"])
    _log_native_block(conn, "ecsv2.roblox.com", NOW_FREE)

    assert _native_frees(conn, NOW_FREE) == []
