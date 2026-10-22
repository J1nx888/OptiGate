"""dashboard/adguard_report_sync.py: back-fills the Report page's
`access_log` with the DNS-tier hard-denies that never reach a logging
call otherwise (a hard-denied domain over HTTPS resolves to the box's own
IP, the connection is refused on port 443, nothing ever calls
log_access()). Network access always goes through adguard_client, which
every test here fakes -- same pattern as test_controller_adguard_discovery.py.
"""
from __future__ import annotations

import re
import threading

import pytest

import adguard_report_sync
import db
import identity

MAC_A = "aa:bb:cc:dd:ee:01"
IP_1 = "192.168.1.10"
BLOCK_PAGE_IP = "192.168.1.200"


@pytest.fixture(autouse=True)
def _default_empty_filters(monkeypatch):
    """correlate_once() now unconditionally calls get_filters_status()
    (needed to resolve a native-block's filterId back to a category or
    AdGuard's own list name) -- default it to an empty list for every
    test here so existing tests that only care about the query log don't
    each need their own mock. Tests exercising native-block resolution
    override this with their own monkeypatch.setattr() call."""
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", lambda *a, **k: [])


def _entry(hostname, client, *, answer_ip=BLOCK_PAGE_IP, time_str="2026-09-09T13:17:13.089285447Z"):
    """A querylog entry shaped like AdGuard Home's real one -- question /
    client / answer / time. answer_ip=None produces an answer-less entry
    (NXDOMAIN-style)."""
    answer = [] if answer_ip is None else [{"type": "A", "value": answer_ip, "ttl": 10}]
    return {
        "question": {"class": "IN", "name": hostname, "type": "A"},
        "client": client,
        "answer": answer,
        "reason": "RewriteRule",
        "time": time_str,
    }


def _insert_domain(conn, pattern, mode="bump", is_global=True):
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) "
        "VALUES (?, ?, 'generic', ?, datetime('now'))",
        (pattern, mode, int(is_global)),
    )
    conn.commit()


def _insert_category_with_domain(conn, name, pattern, *, is_global=True):
    conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, datetime('now'))",
        (name, int(is_global)),
    )
    category_id = conn.execute("SELECT id FROM categories WHERE name = ?", (name,)).fetchone()["id"]
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) "
        "VALUES (?, ?, 'manual', datetime('now'))",
        (category_id, pattern),
    )
    conn.commit()


def _native_entry(hostname, client, *, filter_id=1, reason="FilteredBlackList", time_str="2026-09-14T18:16:20.533082721Z"):
    """A querylog entry shaped like a real AdGuard native-list block --
    confirmed live: {"filterId": 1, "reason": "FilteredBlackList",
    "rule": "||x^", "answer": [{"type": "A", "value": "0.0.0.0", ...}]}."""
    return {
        "question": {"class": "IN", "name": hostname, "type": "A"},
        "client": client,
        "answer": [{"type": "A", "value": "0.0.0.0", "ttl": 10}],
        "reason": reason,
        "filterId": filter_id,
        "rule": f"||{hostname}^",
        "time": time_str,
    }


def _fake_filters(filters):
    return lambda *a, **k: list(filters)


def _fake_log(entries):
    return lambda *a, **k: list(entries)


def _rows(conn):
    return conn.execute(
        "SELECT domain, username, allowed, reason, device_id, ip_address, ts FROM access_log ORDER BY id"
    ).fetchall()


# ============================================================
# correlate_once -- the core back-fill
# ============================================================

def test_writes_a_blocked_row_for_a_bump_domain_hard_deny(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", IP_1)]),
    )

    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    assert written == 1
    row = _rows(conn)[0]
    assert row["domain"] == "www.youtube.com"
    assert row["allowed"] == 0
    assert row["reason"] == "dns_hard_deny"
    assert row["ip_address"] == IP_1


def test_writes_a_blocked_row_for_a_splice_domain_hard_deny(conn, monkeypatch):
    _insert_domain(conn, r"tracker\.example", mode="splice")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("ads.tracker.example", IP_1)]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1
    assert _rows(conn)[0]["domain"] == "ads.tracker.example"


def test_writes_a_blocked_row_for_a_category_domain_hard_deny(conn, monkeypatch):
    _insert_category_with_domain(conn, "Games", re.escape("badgames.com"))
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("badgames.com", IP_1)]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1
    assert _rows(conn)[0]["domain"] == "badgames.com"


def test_ordinary_allowed_lookup_from_a_known_device_writes_an_allowed_row(conn, monkeypatch):
    """An entry whose answer is a real external IP, not the block page --
    the overwhelmingly common case -- from a tracked device must still
    produce a Report row, just an allowed (dns_tier_allowed) one."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", IP_1, answer_ip="142.250.72.206")]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1
    row = _rows(conn)[0]
    assert row["allowed"] == 1
    assert row["reason"] == "dns_tier_allowed"
    # Coarse dedupe key, not the raw queried hostname -- see _dedupe_site_key().
    assert row["domain"] == "youtube.com"
    assert row["ip_address"] == IP_1


def test_ordinary_allowed_lookup_from_an_unknown_device_writes_nothing(conn, monkeypatch):
    """No devices row bound to this IP at all -- nothing for an admin to
    act on, so the allowed back-fill skips it (unlike the hard-deny path,
    which always has a raw IP to fall back to)."""
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", "192.168.1.77", answer_ip="142.250.72.206")]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 0
    assert _rows(conn) == []


def test_repeated_lookups_of_different_subdomains_collapse_into_one_allowed_row(conn, monkeypatch):
    """The coarse site-key dedupe means a page that fans out to a dozen
    subdomains of the same site collapses to one row within
    log_access()'s 5-minute window. `written` counts entries classified
    as loggable, not DB rows written -- the row count is the real
    assertion here."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([
            _entry("www.crunchyroll.com", IP_1, answer_ip="1.2.3.4", time_str="2026-09-09T13:00:00Z"),
            _entry("static.crunchyroll.com", IP_1, answer_ip="1.2.3.5", time_str="2026-09-09T13:00:01Z"),
            _entry("api.crunchyroll.com", IP_1, answer_ip="1.2.3.6", time_str="2026-09-09T13:00:02Z"),
        ]),
    )

    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    rows = _rows(conn)
    assert len(rows) == 1
    assert rows[0]["domain"] == "crunchyroll.com"


def test_ignores_a_domain_this_project_does_not_manage(conn, monkeypatch):
    """Answer IS the block-page IP, but the domain isn't one of ours --
    e.g. an admin's own unrelated AdGuard Rewrites-list entry pointing at
    the same box. Must not be misattributed as our block."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("someones-nas.example", IP_1)]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 0
    assert _rows(conn) == []


# ============================================================
# Native AdGuard-list blocks (dns_category_deny / dns_native_filter_deny)
# ============================================================

def test_native_block_traced_to_a_household_category_is_labeled_and_visible(conn, monkeypatch):
    """The filterId resolves to a filter whose url matches one of the
    household's own categories.subscription_url -- dns_category_deny,
    named after the category."""
    conn.execute(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) "
        "VALUES ('Games', 'https://example.invalid/games.txt', 1, datetime('now'))"
    )
    conn.commit()
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_native_entry("mobalytics.gg", IP_1, filter_id=42)]),
    )
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_filters_status",
        _fake_filters([{"id": 42, "name": "Games", "url": "https://example.invalid/games.txt"}]),
    )

    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    assert written == 1
    row = conn.execute("SELECT domain, reason, block_source FROM access_log").fetchone()
    assert row["domain"] == "mobalytics.gg"
    assert row["reason"] == "dns_category_deny"
    assert row["block_source"] == "Games"


def test_native_block_with_no_matching_category_is_labeled_as_adguard_native(conn, monkeypatch):
    """The filterId resolves to a real AdGuard filter (its own built-in
    default, or a uBlockOrigin extra), but its url matches none of the
    household's own categories -- dns_native_filter_deny, named after the
    filter's own display name."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_native_entry("ecsv2.roblox.com", IP_1, filter_id=1)]),
    )
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_filters_status",
        _fake_filters([{"id": 1, "name": "AdGuard DNS filter", "url": "https://adguardteam.github.io/x.txt"}]),
    )

    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    assert written == 1
    row = conn.execute("SELECT domain, reason, block_source FROM access_log").fetchone()
    assert row["domain"] == "ecsv2.roblox.com"
    assert row["reason"] == "dns_native_filter_deny"
    assert row["block_source"] == "AdGuard DNS filter"


def test_native_block_with_unresolvable_filter_id_still_gets_logged(conn, monkeypatch):
    """A filterId this cycle's filter list doesn't recognize (removed
    between the block and this poll) still produces a row -- a block with
    an unresolved source is still more visible than no row at all."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_native_entry("somesite.example", IP_1, filter_id=999)]),
    )
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", _fake_filters([]))

    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    assert written == 1
    row = conn.execute("SELECT reason, block_source FROM access_log").fetchone()
    assert row["reason"] == "dns_native_filter_deny"
    assert row["block_source"] == "AdGuard"


def test_native_block_detection_works_without_a_block_page_ip_configured(conn, monkeypatch):
    """DASHBOARD_URL being unset (block_page_ip=None/empty) must not
    suppress native-block visibility -- only the $dnsrewrite hard-deny
    half needs it."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_native_entry("mobalytics.gg", IP_1)]),
    )
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", _fake_filters([]))

    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", None)

    assert written == 1
    assert conn.execute("SELECT reason FROM access_log").fetchone()["reason"] == "dns_native_filter_deny"


def test_not_filtered_not_found_is_not_treated_as_a_native_block(conn, monkeypatch):
    """A plain NotFilteredNotFound/RewriteRule entry must never be
    misread as a native-list block."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("example.com", IP_1, answer_ip="93.184.216.34")]),
    )

    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    rows = _rows(conn)
    assert all(r["reason"] not in ("dns_category_deny", "dns_native_filter_deny") for r in rows)


def test_attributes_the_row_to_the_resolved_device_and_user(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    device_id = conn.execute("SELECT id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()["id"]
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid1','Kid One','h',?)",
        (db.now_iso(),),
    )
    user_id = conn.execute("SELECT id FROM users WHERE username = 'kid1'").fetchone()["id"]
    conn.execute("UPDATE devices SET user_id = ? WHERE id = ?", (user_id, device_id))
    conn.commit()
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", IP_1)]),
    )

    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    row = _rows(conn)[0]
    assert row["username"] == "kid1"
    assert row["device_id"] == device_id


def test_still_logs_against_the_raw_ip_when_no_device_is_bound(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", "192.168.1.77")]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1
    row = _rows(conn)[0]
    assert row["username"] == "(unauthenticated)"
    assert row["device_id"] is None
    assert row["ip_address"] == "192.168.1.77"


def test_advances_the_watermark_and_a_second_pass_re_logs_nothing(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", IP_1, time_str="2026-09-09T13:00:00Z")]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1
    assert db.get_setting(conn, "adguard_report_sync_watermark") == "2026-09-09T13:00:00Z"
    # same entry, same page, next poll -- already at/under the watermark
    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 0
    assert len(_rows(conn)) == 1


def test_only_new_entries_past_the_watermark_are_processed(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    db.set_setting(conn, "adguard_report_sync_watermark", "2026-09-09T13:00:00Z")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([
            _entry("www.youtube.com", IP_1, time_str="2026-09-09T12:59:59Z"),  # stale
            _entry("www.youtube.com", IP_1, time_str="2026-09-09T13:00:05Z"),  # new
        ]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1
    assert db.get_setting(conn, "adguard_report_sync_watermark") == "2026-09-09T13:00:05Z"


def test_empty_querylog_is_a_clean_no_op(conn, monkeypatch):
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_query_log", _fake_log([]))
    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 0


def test_malformed_entries_are_skipped_without_failing_the_batch(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([
            {"client": IP_1, "time": None},  # missing time
            {"question": None, "client": IP_1, "answer": [], "time": "2026-09-09T13:17:13Z"},  # no question
            {"question": {"name": "www.youtube.com"}, "client": None,
             "answer": [{"type": "A", "value": BLOCK_PAGE_IP}], "time": "2026-09-09T13:17:14Z"},  # no client
            _entry("www.youtube.com", IP_1, time_str="2026-09-09T13:17:15Z"),  # the one good entry
        ]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 1


def test_answerless_entry_is_not_treated_as_a_block(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_entry("www.youtube.com", IP_1, answer_ip=None)]),
    )

    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 0


# ============================================================
# prune_allowed_rows() -- retention for the allowed-traffic sample
# ============================================================

def _insert_access_log_row(conn, *, reason, ts, allowed=1, domain="example.com"):
    conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason) "
        "VALUES (?, NULL, '(unauthenticated)', ?, NULL, ?, ?)",
        (ts, domain, int(allowed), reason),
    )
    conn.commit()


def test_prune_allowed_rows_deletes_only_old_dns_tier_allowed_rows(conn):
    old_iso = db.iso_secs_ago(31 * 86400)
    recent_iso = db.iso_secs_ago(1 * 86400)
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=old_iso)
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=recent_iso)
    # An old row of a DIFFERENT reason (a real block) must survive --
    # this function only ever touches its own reason code.
    _insert_access_log_row(conn, reason="dns_hard_deny", ts=old_iso, allowed=0)

    deleted = adguard_report_sync.prune_allowed_rows(conn)

    assert deleted == 1
    remaining = {(r["reason"], r["ts"]) for r in _rows(conn)}
    assert ("dns_tier_allowed", recent_iso) in remaining
    assert ("dns_hard_deny", old_iso) in remaining
    assert ("dns_tier_allowed", old_iso) not in remaining


def test_prune_allowed_rows_respects_a_custom_retention_window(conn):
    ts = db.iso_secs_ago(8 * 86400)
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=ts)

    assert adguard_report_sync.prune_allowed_rows(conn, retention_days=30) == 0
    assert adguard_report_sync.prune_allowed_rows(conn, retention_days=7) == 1


# ============================================================
# start() -- the background poll loop
# ============================================================

def test_start_runs_correlate_repeatedly(conn, monkeypatch, wait_until):
    monkeypatch.setenv("DASHBOARD_URL", f"http://{BLOCK_PAGE_IP}:8787")
    db.set_setting(conn, "adguard_url", "http://127.0.0.1:3000")
    db.set_setting(conn, "adguard_password", "secret")
    calls = []
    monkeypatch.setattr(
        adguard_report_sync, "correlate_once",
        lambda *a, **k: calls.append(1) or 0,
    )
    stop = threading.Event()

    thread = adguard_report_sync.start(interval=0.02, stop_event=stop)
    try:
        wait_until(lambda: len(calls) >= 2)
    finally:
        stop.set()
        thread.join(timeout=1)

    assert thread.daemon is True
    assert len(calls) >= 2


def test_start_survives_an_adguard_error_without_dying(conn, monkeypatch, wait_until):
    monkeypatch.setenv("DASHBOARD_URL", f"http://{BLOCK_PAGE_IP}:8787")
    db.set_setting(conn, "adguard_url", "http://127.0.0.1:3000")
    db.set_setting(conn, "adguard_password", "secret")
    calls = []

    def _boom(*a, **k):
        calls.append(1)
        raise adguard_report_sync.adguard_client.AdGuardError("unreachable")

    monkeypatch.setattr(adguard_report_sync, "correlate_once", _boom)
    stop = threading.Event()

    thread = adguard_report_sync.start(interval=0.02, stop_event=stop)
    try:
        wait_until(lambda: len(calls) >= 2)
    finally:
        stop.set()
        thread.join(timeout=1)

    assert len(calls) >= 2, "loop should keep polling after an AdGuardError, not die"


def test_start_runs_with_no_block_page_ip_when_dashboard_url_is_not_a_plain_ip(conn, monkeypatch, wait_until):
    """correlate_once() must still run without a usable block-page IP --
    only its $dnsrewrite hard-deny half needs one (see its own docstring);
    native-block visibility works regardless, so an unconfigured/
    unparseable DASHBOARD_URL is no longer a reason to skip the cycle."""
    monkeypatch.setenv("DASHBOARD_URL", "http://dashboard.example.com:8787")
    db.set_setting(conn, "adguard_url", "http://127.0.0.1:3000")
    db.set_setting(conn, "adguard_password", "secret")
    calls = []
    monkeypatch.setattr(adguard_report_sync, "correlate_once", lambda *a, **k: calls.append(a[-1]) or 0)
    stop = threading.Event()

    thread = adguard_report_sync.start(interval=0.02, stop_event=stop)
    try:
        wait_until(lambda: calls)
    finally:
        stop.set()
        thread.join(timeout=1)

    assert calls, "correlate_once should still run for native-block visibility"
    assert all(not c for c in calls), "block_page_ip should be falsy when DASHBOARD_URL isn't a plain IP"


def test_own_custom_rule_blocks_are_not_logged_as_approvable_or_allowed(conn, monkeypatch):
    """internal #54: a hit on AdGuard's custom-rules list (filterId 0 -- this
    project's anti-DoH and ECH-strip rules) must not become an approvable
    native-block row (approving it re-opened a DoH endpoint), nor be
    logged as an allowed lookup because of its 0.0.0.0 answer."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_native_entry("dns.google", IP_1, filter_id=0)]),
    )
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", _fake_filters([]))

    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    assert written == 0
    assert _rows(conn) == []


def test_a_safesearch_rewrite_is_not_logged_as_a_block(conn, monkeypatch):
    """internal #54: FilteredSafeSearch is AdGuard answering with the safe
    version of the site, not a block; approving it disabled SafeSearch."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([_native_entry("www.youtube.com", IP_1, filter_id=-1, reason="FilteredSafeSearch")]),
    )
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", _fake_filters([]))

    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)

    assert all(row["allowed"] == 1 for row in _rows(conn))


def test_prune_old_rows_ages_out_blocks_and_network_events_but_keeps_pending_requests(conn):
    """internal #104: block rows and network_events were never pruned."""
    old = db.iso_secs_ago(400 * 86400)
    rows = [
        ("tracker.example", "dns_native_filter_deny", db.iso_secs_ago(40 * 86400), None),
        ("site.example", "dns_hard_deny", old, None),
        ("pending.example", "dns_hard_deny", old, old),
        ("recent.example", "dns_hard_deny", db.now_iso(), None),
    ]
    for domain, reason, ts, requested in rows:
        conn.execute(
            "INSERT INTO access_log (ts, username, domain, allowed, reason, approval_requested_at) "
            "VALUES (?, 'kid', ?, 0, ?, ?)",
            (ts, domain, reason, requested),
        )
    conn.execute(
        "INSERT INTO network_events (event_type, mac_address, ipv4_address, source, observed_at) "
        "VALUES ('ip_changed', 'aa:bb:cc:00:00:01', '192.168.1.5', 'rtnetlink', ?)",
        (old,),
    )
    conn.commit()

    adguard_report_sync.prune_old_rows(conn)

    left = {r[0] for r in conn.execute("SELECT domain FROM access_log")}
    assert left == {"pending.example", "recent.example"}
    assert conn.execute("SELECT COUNT(*) FROM network_events").fetchone()[0] == 0


def test_back_fill_pages_back_and_keeps_each_rows_real_time(conn, monkeypatch):
    """internal #123: only the newest page was read (the rest of a busy interval
    was lost), and every row was stamped with the poll time."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    pages = {
        None: [_native_entry("a.example", IP_1, time_str="2026-09-09T13:00:05Z"),
               _native_entry("b.example", IP_1, time_str="2026-09-09T13:00:04Z")],
        "2026-09-09T13:00:04Z": [_native_entry("c.example", IP_1, time_str="2026-09-09T13:00:03Z")],
    }
    calls = []

    def fake_log(*a, older_than=None, **k):
        calls.append(older_than)
        return list(pages.get(older_than, []))

    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_query_log", fake_log)
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", _fake_filters([]))

    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP, limit=2)

    assert calls == [None, "2026-09-09T13:00:04Z"]
    rows = {r["domain"]: r["ts"] for r in _rows(conn)}
    assert rows == {"a.example": "2026-09-09T13:00:05Z", "b.example": "2026-09-09T13:00:04Z",
                    "c.example": "2026-09-09T13:00:03Z"}


# ============================================================
# one write per cycle (internal #166)
# ============================================================

def _two_blocked_lookups(conn, monkeypatch):
    _insert_domain(conn, r"youtube\.com", mode="bump")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    monkeypatch.setattr(
        adguard_report_sync.adguard_client, "get_query_log",
        _fake_log([
            _entry("www.youtube.com", IP_1, time_str="2026-09-09T13:17:13.089285447Z"),
            _entry("m.youtube.com", IP_1, time_str="2026-09-09T13:17:14.089285447Z"),
        ]),
    )


def test_a_cycles_rows_and_its_watermark_are_one_transaction(conn, monkeypatch):
    _two_blocked_lookups(conn, monkeypatch)
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    written = adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)
    conn.set_trace_callback(None)

    assert written == 2 and len(_rows(conn)) == 2
    begins = [i for i, s in enumerate(statements) if s.startswith("BEGIN")]
    inserts = [i for i, s in enumerate(statements) if s.startswith("INSERT INTO access_log")]
    assert len(begins) == 1 and len(inserts) == 2
    assert all(i > begins[0] for i in inserts) and statements[-1] == "COMMIT"


def test_a_cycle_that_cannot_write_keeps_its_watermark_so_the_next_one_reads_the_entries_again(conn, monkeypatch):
    import sqlite3

    _two_blocked_lookups(conn, monkeypatch)
    conn.execute("PRAGMA busy_timeout=50")
    other = db.get_conn()
    other.execute("BEGIN IMMEDIATE")  # another process is mid-write
    try:
        with pytest.raises(sqlite3.OperationalError):
            adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert _rows(conn) == [] and not conn.in_transaction
    assert adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP) == 2
    assert len(_rows(conn)) == 2


def test_a_cycle_with_nothing_new_takes_no_write_lock(conn, monkeypatch):
    _two_blocked_lookups(conn, monkeypatch)
    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)
    before = conn.total_changes
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)
    conn.set_trace_callback(None)

    assert conn.total_changes == before
    assert not [s for s in statements if s.startswith("BEGIN")]
