"""common/matching.py: domain suffix matching, path matching, LAN check."""
from __future__ import annotations

import signal
import threading
import time
import tracemalloc

import pytest

import db
import matching


def _add_domain(conn, pattern, mode="splice", is_global=1, kind="generic"):
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, note, created_at) "
        "VALUES (?, ?, ?, ?, NULL, ?)",
        (pattern, mode, kind, is_global, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM domains WHERE pattern = ?", (pattern,)).fetchone()


# ---------------------------------------------------------------- find_domain

def test_find_domain_exact_and_subdomain_match(conn):
    _add_domain(conn, r"crunchyroll\.com")
    assert matching.find_domain(conn, "crunchyroll.com") is not None
    assert matching.find_domain(conn, "www.crunchyroll.com") is not None
    assert matching.find_domain(conn, "a.b.crunchyroll.com") is not None


def test_find_domain_rejects_substring_prefix_bypass(conn):
    """S2.1: evil-jsdelivr.net must NOT match a jsdelivr\\.net rule."""
    _add_domain(conn, r"jsdelivr\.net")
    assert matching.find_domain(conn, "evil-jsdelivr.net") is None
    assert matching.find_domain(conn, "cdn.jsdelivr.net") is not None


def test_find_domain_rejects_suffix_appended_bypass(conn):
    """S2.1: crunchyroll.com.attacker.example must NOT match crunchyroll\\.com."""
    _add_domain(conn, r"crunchyroll\.com")
    assert matching.find_domain(conn, "crunchyroll.com.attacker.example") is None


def test_find_domain_is_case_insensitive(conn):
    _add_domain(conn, r"crunchyroll\.com")
    assert matching.find_domain(conn, "CRUNCHYROLL.COM") is not None
    assert matching.find_domain(conn, "WwW.Crunchyroll.CoM") is not None


def test_find_domain_strips_trailing_dot_and_whitespace(conn):
    _add_domain(conn, r"crunchyroll\.com")
    assert matching.find_domain(conn, "crunchyroll.com.") is not None
    assert matching.find_domain(conn, "  crunchyroll.com  ") is not None


def test_find_domain_no_match_returns_none(conn):
    _add_domain(conn, r"crunchyroll\.com")
    assert matching.find_domain(conn, "example.com") is None


def test_find_domain_empty_hostname_returns_none(conn):
    _add_domain(conn, r"crunchyroll\.com")
    assert matching.find_domain(conn, "") is None
    assert matching.find_domain(conn, None) is None  # type: ignore[arg-type]


def test_find_domain_first_match_wins_by_insertion_order(conn):
    row_a = _add_domain(conn, r"crunchyroll\.com", mode="splice")
    row_b = _add_domain(conn, r"[a-z]+\.com", mode="bump")  # broader, inserted later
    result = matching.find_domain(conn, "crunchyroll.com")
    assert result["id"] == row_a["id"]
    assert result["mode"] == "splice"
    # sanity: the broader pattern is reachable for hosts the first doesn't match
    assert matching.find_domain(conn, "example.com")["id"] == row_b["id"]


def test_find_domain_skips_invalid_regex_pattern_without_raising(conn):
    """A malformed pattern (e.g. an unbalanced group) must be skipped, not
    crash the whole lookup for every other row."""
    _add_domain(conn, r"(unbalanced", mode="splice")
    _add_domain(conn, r"crunchyroll\.com", mode="bump")
    result = matching.find_domain(conn, "crunchyroll.com")
    assert result is not None
    assert result["mode"] == "bump"


# ---------------------------------------------------------------- path_allowed

def test_path_allowed_no_rules_returns_false(conn):
    domain = _add_domain(conn, r"example\.com", mode="bump")
    assert matching.path_allowed(conn, domain["id"], "/anything") is False


def test_path_allowed_matches_configured_pattern(conn):
    domain = _add_domain(conn, r"example\.com", mode="bump")
    conn.execute(
        "INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
        (domain["id"], r"^/discover"),
    )
    conn.commit()
    assert matching.path_allowed(conn, domain["id"], "/discover/seasonal") is True
    assert matching.path_allowed(conn, domain["id"], "/other") is False


def test_path_allowed_defaults_path_to_slash(conn):
    domain = _add_domain(conn, r"example\.com", mode="bump")
    conn.execute(
        "INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain["id"], r"^/$")
    )
    conn.commit()
    assert matching.path_allowed(conn, domain["id"], "") is True
    assert matching.path_allowed(conn, domain["id"], None) is True


def test_path_allowed_skips_invalid_regex_pattern(conn):
    domain = _add_domain(conn, r"example\.com", mode="bump")
    conn.execute(
        "INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain["id"], r"(unbalanced")
    )
    conn.commit()
    assert matching.path_allowed(conn, domain["id"], "/anything") is False


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="SIGALRM timeout guard is Unix-only")
def test_path_allowed_does_not_hang_on_catastrophic_backtracking(conn):
    """An admin-supplied domain_paths pattern is matched via re.search()
    against the client-controlled request path -- dashboard.py's own
    validation only confirms re.compile() succeeds, not that the pattern
    is safe. A classic catastrophic-backtracking pattern ((a+)+$) against
    a long run of a's with no terminating match takes exponential time
    under Python's stdlib `re`; this confirms path_allowed() completes
    quickly (via _search_with_timeout's SIGALRM guard) instead of hanging
    the calling process."""
    domain = _add_domain(conn, r"example\.com", mode="bump")
    conn.execute(
        "INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain["id"], r"(a+)+$")
    )
    conn.commit()
    evil_path = "/" + "a" * 40 + "!"  # matches nothing -- forces full backtracking

    start = time.monotonic()
    result = matching.path_allowed(conn, domain["id"], evil_path)
    elapsed = time.monotonic() - start

    assert elapsed < 2.0, f"path_allowed() took {elapsed:.2f}s against a catastrophic pattern -- the timeout guard did not fire"
    assert result is False


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="SIGALRM timeout guard is Unix-only")
@pytest.mark.parametrize("mode, found", [("bump", True), ("trusted", False)], ids=["bump", "trusted"])
def test_find_domain_does_not_hang_on_catastrophic_backtracking(conn, mode, found):
    """Same guard, same reasoning, for the other regex-matching call
    site (find_domain's hostname match). A row that restricts the host
    counts as matching when its pattern times out, so the host doesn't
    fall to the unconfigured default-allow; a trusted row doesn't
    (internal #463)."""
    _add_domain(conn, r"(a+)+$", mode=mode)
    evil_hostname = "a" * 40 + "!"

    start = time.monotonic()
    result = matching.find_domain(conn, evil_hostname)
    elapsed = time.monotonic() - start

    assert elapsed < 2.0, f"find_domain() took {elapsed:.2f}s against a catastrophic pattern -- the timeout guard did not fire"
    assert (result is not None) is found


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="SIGALRM timeout guard is Unix-only")
def test_search_with_timeout_fails_closed_off_the_main_thread(monkeypatch):
    """signal.signal() raises ValueError off the main thread, so the
    SIGALRM guard can't be used there -- find_categories_for_hostname()
    is called from dashboard.py's route handlers and
    dns_report_sync.py, both running on waitress's multi-threaded
    worker pool, simulated here directly with a background thread. Off
    the main thread, the search must still complete quickly and fail
    closed (no match) via the subprocess fallback
    (_search_in_subprocess), not hang for as long as the pattern's real
    backtracking cost would otherwise take."""
    import matching as matching_module

    rx = matching_module._domain_regex(r"(a+)+$")
    evil_text = "a" * 40 + "!"  # matches nothing -- forces full backtracking
    result: dict[str, object] = {}

    def _run():
        start = time.monotonic()
        result["matched"] = matching_module._search_with_timeout(rx, evil_text)
        result["elapsed"] = time.monotonic() - start

    thread = threading.Thread(target=_run)
    thread.start()
    thread.join(timeout=5.0)

    assert not thread.is_alive(), "background thread never returned -- the subprocess fallback did not bound the search"
    assert result["elapsed"] < 3.0, f"took {result['elapsed']:.2f}s off the main thread -- the guard did not fire"
    assert result["matched"] is False


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="SIGALRM timeout guard is Unix-only")
def test_search_with_timeout_returns_the_callers_answer_off_the_main_thread():
    import matching as matching_module

    rx = matching_module._domain_regex(r"(a+)+$")
    result: dict[str, object] = {}
    thread = threading.Thread(
        target=lambda: result.update(matched=matching_module._search_with_timeout(rx, "a" * 40 + "!", when_slow=True)))
    thread.start()
    thread.join(timeout=5.0)

    assert result["matched"] is True


class _AlarmAsTheTimerStops:
    """Stands in for the signal module: the alarm goes off just as the timer
    is being turned off, as on a stalled machine when a quick search ends
    right at the deadline (seen in CI 2026-10-24)."""

    SIGALRM = 14
    ITIMER_REAL = 0

    def __init__(self) -> None:
        self._handler = None

    def signal(self, signum, handler):
        previous, self._handler = self._handler, handler
        return previous

    def setitimer(self, which, seconds):
        if seconds == 0 and self._handler is not None:
            self._handler(self.SIGALRM, None)


def test_an_alarm_that_lands_after_the_search_has_finished_never_escapes(monkeypatch):
    """The answer is already known, so a late alarm changes nothing: the
    match stands, and no _RegexTimedOut escapes into find_domain()."""
    monkeypatch.setattr(matching, "signal", _AlarmAsTheTimerStops())

    assert matching._search_with_timeout(matching._domain_regex(r"example\.com"), "example.com") is True


# ---------------------------------------------------------- ip_in_configured_lan

def test_ip_in_configured_lan_disabled_when_blank(conn):
    # no 'local_network' setting at all
    assert matching.ip_in_configured_lan(conn, "8.8.8.8") is True
    db.set_setting(conn, "local_network", "   ")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "8.8.8.8") is True


def test_ip_in_configured_lan_checks_cidr(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "192.168.1.42") is True
    assert matching.ip_in_configured_lan(conn, "10.0.0.1") is False


def test_ip_in_configured_lan_multiple_cidrs(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24 10.0.0.0/8")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "192.168.1.5") is True
    assert matching.ip_in_configured_lan(conn, "10.5.5.5") is True
    assert matching.ip_in_configured_lan(conn, "172.16.0.1") is False


def test_ip_in_configured_lan_bad_cidr_entry_is_skipped(conn):
    db.set_setting(conn, "local_network", "not-a-cidr 192.168.1.0/24")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "192.168.1.5") is True
    assert matching.ip_in_configured_lan(conn, "10.0.0.1") is False


def test_ip_in_configured_lan_bad_client_ip_fails_closed(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "not-an-ip") is False


def test_ip_in_configured_lan_ipv6(conn):
    db.set_setting(conn, "local_network", "fd00::/8")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "fd00::1") is True
    assert matching.ip_in_configured_lan(conn, "2001:db8::1") is False


def test_ip_in_configured_lan_ipv4_cidr_does_not_match_ipv6(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    assert matching.ip_in_configured_lan(conn, "::1") is False


# --------------------------------------------------------------- user helpers

def test_user_has_domain(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES ('kid1', 'Kid One', 'x', ?)",
        (db.now_iso(),),
    )
    conn.commit()
    user = _user(conn, "kid1")

    domain = _add_domain(conn, r"example\.com", is_global=0)
    assert matching.user_has_domain(conn, user["id"], domain["id"]) is False
    conn.execute(
        "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user["id"], domain["id"])
    )
    conn.commit()
    assert matching.user_has_domain(conn, user["id"], domain["id"]) is True


def test_user_has_show_is_case_insensitive_on_series_id(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES ('kid1', 'Kid One', 'x', ?)",
        (db.now_iso(),),
    )
    conn.commit()
    user = _user(conn, "kid1")
    conn.execute(
        "INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GYE5K0XVR', 'Ace Attorney')",
        (user["id"],),
    )
    conn.commit()
    assert matching.user_has_show(conn, user["id"], "gye5k0xvr") is True
    assert matching.user_has_show(conn, user["id"], "OTHERID") is False


# --------------------------------------------- category/schedule targeting (Phase 8)

def _add_category(conn, name, is_global=0):
    conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, ?)",
        (name, is_global, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM categories WHERE name = ?", (name,)).fetchone()


def _add_schedule(conn, name, is_global=0):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) VALUES (?, 'UTC', 0, ?, ?)",
        (name, is_global, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, ?, ?, ?)", (schedule_id, 'mon', '08:00', '15:00'),
    )
    conn.commit()
    return conn.execute("SELECT * FROM schedules WHERE name = ?", (name,)).fetchone()


def _user(conn, username):
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def _add_user(conn, username):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES (?, ?, 'x', ?)",
        (username, username, db.now_iso()),
    )
    conn.commit()
    return _user(conn, username)


def _add_group(conn, name):
    conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, db.now_iso()))
    conn.commit()
    return conn.execute("SELECT * FROM groups WHERE name = ?", (name,)).fetchone()


def _add_device(conn, mac, user_id=None, group_id=None):
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, group_id, is_authenticated, created_at) "
        "VALUES (?, ?, ?, 1, ?)",
        (mac, user_id, group_id, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM devices WHERE mac_address = ?", (mac,)).fetchone()


def test_category_applies_to_device_via_is_global(conn):
    category = _add_category(conn, "Adult", is_global=1)
    device = _add_device(conn, "aa:bb:cc:dd:ee:01")
    assert matching.category_applies_to_device(conn, device, category) is True


def test_category_applies_to_device_via_user_assignment(conn):
    user = _add_user(conn, "kid1")
    category = _add_category(conn, "Social Media")
    device = _add_device(conn, "aa:bb:cc:dd:ee:02", user_id=user["id"])
    assert matching.category_applies_to_device(conn, device, category) is False
    conn.execute(
        "INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category["id"], user["id"])
    )
    conn.commit()
    assert matching.category_applies_to_device(conn, device, category) is True


def test_category_applies_to_device_via_group_assignment(conn):
    group = _add_group(conn, "TVs")
    category = _add_category(conn, "Gaming")
    device = _add_device(conn, "aa:bb:cc:dd:ee:03", group_id=group["id"])
    assert matching.category_applies_to_device(conn, device, category) is False
    conn.execute(
        "INSERT INTO category_groups (category_id, group_id) VALUES (?, ?)", (category["id"], group["id"])
    )
    conn.commit()
    assert matching.category_applies_to_device(conn, device, category) is True


def test_category_applies_to_device_via_direct_device_assignment(conn):
    category = _add_category(conn, "Vaping")
    device = _add_device(conn, "aa:bb:cc:dd:ee:04")
    assert matching.category_applies_to_device(conn, device, category) is False
    conn.execute(
        "INSERT INTO category_devices (category_id, device_id) VALUES (?, ?)", (category["id"], device["id"])
    )
    conn.commit()
    assert matching.category_applies_to_device(conn, device, category) is True


def test_category_applies_to_device_unrelated_user_grant_does_not_leak(conn):
    other_user = _add_user(conn, "kid_other")
    category = _add_category(conn, "Gambling")
    device = _add_device(conn, "aa:bb:cc:dd:ee:05")  # no user/group at all
    conn.execute(
        "INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category["id"], other_user["id"])
    )
    conn.commit()
    assert matching.category_applies_to_device(conn, device, category) is False


def test_schedule_applies_to_device_via_is_global(conn):
    schedule = _add_schedule(conn, "Bedtime", is_global=1)
    device = _add_device(conn, "aa:bb:cc:dd:ee:06")
    assert matching.schedule_applies_to_device(conn, device, schedule) is True


def test_schedule_applies_to_device_via_user_group_device_assignment(conn):
    user = _add_user(conn, "kid2")
    group = _add_group(conn, "Gaming Computers")
    device_via_user = _add_device(conn, "aa:bb:cc:dd:ee:07", user_id=user["id"])
    device_via_group = _add_device(conn, "aa:bb:cc:dd:ee:08", group_id=group["id"])
    device_via_direct = _add_device(conn, "aa:bb:cc:dd:ee:09")
    schedule = _add_schedule(conn, "School hours")

    assert matching.schedule_applies_to_device(conn, device_via_user, schedule) is False
    assert matching.schedule_applies_to_device(conn, device_via_group, schedule) is False
    assert matching.schedule_applies_to_device(conn, device_via_direct, schedule) is False

    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule["id"], user["id"]))
    conn.execute("INSERT INTO schedule_groups (schedule_id, group_id) VALUES (?, ?)", (schedule["id"], group["id"]))
    conn.execute(
        "INSERT INTO schedule_devices (schedule_id, device_id) VALUES (?, ?)",
        (schedule["id"], device_via_direct["id"]),
    )
    conn.commit()

    assert matching.schedule_applies_to_device(conn, device_via_user, schedule) is True
    assert matching.schedule_applies_to_device(conn, device_via_group, schedule) is True
    assert matching.schedule_applies_to_device(conn, device_via_direct, schedule) is True


# ---------------------------------------------------- schedule_applies_to_target

def test_schedule_applies_to_target_via_is_global(conn):
    schedule = _add_schedule(conn, "Bedtime", is_global=1)
    assert matching.schedule_applies_to_target(conn, schedule, user_id=999) is True


def test_schedule_applies_to_target_via_bare_user_id_no_device_needed(conn):
    """A caller with only a user id in hand, no device row at all, can
    still get a real answer -- used by the user detail page's 'active
    right now' display."""
    user = _add_user(conn, "kid3")
    schedule = _add_schedule(conn, "Free Time")
    assert matching.schedule_applies_to_target(conn, schedule, user_id=user["id"]) is False
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule["id"], user["id"]))
    conn.commit()
    assert matching.schedule_applies_to_target(conn, schedule, user_id=user["id"]) is True


def test_schedule_applies_to_target_via_group_id(conn):
    group = _add_group(conn, "TVs")
    schedule = _add_schedule(conn, "Bedtime")
    assert matching.schedule_applies_to_target(conn, schedule, group_id=group["id"]) is False
    conn.execute("INSERT INTO schedule_groups (schedule_id, group_id) VALUES (?, ?)", (schedule["id"], group["id"]))
    conn.commit()
    assert matching.schedule_applies_to_target(conn, schedule, group_id=group["id"]) is True


def test_schedule_applies_to_target_no_ids_and_not_global_is_false(conn):
    schedule = _add_schedule(conn, "Bedtime")
    assert matching.schedule_applies_to_target(conn, schedule) is False


# --------------------------------------------------- find_categories_for_hostname

def _add_category_domain(conn, category_id, pattern, source="manual"):
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, ?, ?)",
        (category_id, pattern, source, db.now_iso()),
    )
    conn.commit()


def test_find_categories_for_hostname_finds_every_matching_category(conn):
    facebook = _add_category(conn, "Facebook")
    gambling = _add_category(conn, "Gambling")
    _add_category_domain(conn, facebook["id"], r"facebook\.com")
    _add_category_domain(conn, gambling["id"], r"facebook\.com")  # deliberately also listed here

    results = matching.find_categories_for_hostname(conn, "facebook.com")

    names = {m["category"]["name"] for m in results}
    assert names == {"Facebook", "Gambling"}


def test_find_categories_for_hostname_matches_a_subdomain(conn):
    category = _add_category(conn, "Gambling")
    _add_category_domain(conn, category["id"], r"bet\.example\.com")
    results = matching.find_categories_for_hostname(conn, "www.bet.example.com")
    assert len(results) == 1
    assert results[0]["pattern"] == r"bet\.example\.com"


def test_a_name_longer_than_dns_allows_costs_little_and_still_matches_its_category(conn):
    """Every suffix of a made-up 64,000-character name was built, gigabytes in all (internal #823)."""
    category = conn.execute("INSERT INTO categories (name, created_at) VALUES ('Games', ?)", (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
                 (category, r"games\.example", db.now_iso()))
    huge = "a." * 32000 + "games.example"

    tracemalloc.start()
    found = matching.find_categories_for_hostname(conn, huge)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    assert [match["category"]["name"] for match in found] == ["Games"]
    assert peak < 2 * 1024 * 1024


@pytest.mark.parametrize("front", ["", "c.", "cc.", "c", "c" * 60 + "."])
def test_a_long_names_suffixes_are_whole_labels(front):
    longest = "b." * 120 + "site.example"
    assert len(longest) == matching.MAX_NAME_LENGTH - 1
    name = front + longest

    suffixes = [pattern.replace("\\", "") for pattern in matching._candidate_exact_patterns(name)]

    whole = [name] + [name[dot + 1:] for dot, char in enumerate(name) if char == "."]
    assert suffixes == [suffix for suffix in whole if len(suffix) <= matching.MAX_NAME_LENGTH]


def test_find_categories_for_hostname_no_match_returns_empty_list(conn):
    category = _add_category(conn, "Gambling")
    _add_category_domain(conn, category["id"], r"bet\.example\.com")
    assert matching.find_categories_for_hostname(conn, "totally-unrelated.example") == []


def test_find_categories_for_hostname_flags_an_override_exemption(conn):
    category = _add_category(conn, "Gambling")
    _add_category_domain(conn, category["id"], r"casino\.example\.com")
    conn.execute(
        "INSERT INTO category_overrides (category_id, pattern, created_at) VALUES (?, ?, ?)",
        (category["id"], r"casino\.example\.com", db.now_iso()),
    )
    conn.commit()

    results = matching.find_categories_for_hostname(conn, "casino.example.com")

    assert len(results) == 1
    assert results[0]["overridden"] is True


def test_find_categories_for_hostname_blank_input_returns_empty_list(conn):
    assert matching.find_categories_for_hostname(conn, "") == []
    assert matching.find_categories_for_hostname(conn, "   ") == []


def test_find_categories_for_hostname_no_categories_at_all(conn):
    """An empty `categories` table must short-circuit before either SQL
    pass runs, not just return an empty result after querying anyway."""
    assert matching.find_categories_for_hostname(conn, "facebook.com") == []


def test_find_categories_for_hostname_finds_a_typed_hyphenated_domain(conn):
    r"""The add form stores `casino-site\.example` (wildcard_to_pattern
    leaves hyphens alone); a pasted or synced row is re.escape()'d with
    `\-`. Both must be found (the internal planning notes)."""
    typed = _add_category(conn, "Typed")
    synced = _add_category(conn, "Synced")
    _add_category_domain(conn, typed["id"], matching.wildcard_to_pattern("casino-site.example"))
    _add_category_domain(conn, synced["id"], r"casino\-site\.example", source="subscription")
    results = matching.find_categories_for_hostname(conn, "www.casino-site.example")
    assert [(m["category"]["name"], m["pattern"]) for m in results] == [
        ("Synced", r"casino\-site\.example"), ("Typed", r"casino-site\.example"),
    ]


# --- fast (exact-match) vs slow (GLOB-filtered custom-regex) path ---------
# verified to agree on every case the single-pass regex scan above
# already covers, plus the split itself.

def test_candidate_exact_patterns_are_escaped_suffixes_most_specific_first(conn):
    assert matching._candidate_exact_patterns("www.example.com") == [
        r"www\.example\.com", r"example\.com", "com",
    ]


def test_find_categories_for_hostname_fast_path_matches_a_subscription_style_literal(conn):
    # Mirrors exactly what category_fetch.py stores: re.escape()'d,
    # source='subscription' -- must be found via the fast exact-match
    # path alone, with no complex-pattern fallback needed.
    category = _add_category(conn, "Gambling")
    _add_category_domain(conn, category["id"], r"bet\.example\.com", source="subscription")
    results = matching.find_categories_for_hostname(conn, "www.bet.example.com")
    assert len(results) == 1
    assert results[0]["pattern"] == r"bet\.example\.com"


def test_find_categories_for_hostname_slow_path_still_catches_a_custom_manual_regex(conn):
    # A hand-typed pattern the fast exact-match path can't recognize
    # (not a plain re.escape()'d literal) -- correctness depends on the
    # GLOB-filtered slow-path fallback actually running.
    category = _add_category(conn, "Gambling")
    _add_category_domain(conn, category["id"], r".*\.badcasino\.(com|net)", source="manual")
    results = matching.find_categories_for_hostname(conn, "sub.badcasino.net")
    assert len(results) == 1
    assert results[0]["pattern"] == r".*\.badcasino\.(com|net)"


def test_find_categories_for_hostname_slow_path_never_scans_subscription_rows(conn):
    # The slow path is scoped to source='manual' only -- a
    # subscription-sourced row is always a plain literal by construction
    # (category_fetch.py always re.escape()s), so restricting the GLOB
    # fallback to manual rows must never cause a real miss.
    category = _add_category(conn, "Gambling")
    _add_category_domain(conn, category["id"], r"plainsite\.example", source="subscription")
    results = matching.find_categories_for_hostname(conn, "plainsite.example")
    assert len(results) == 1


def test_find_categories_for_hostname_slow_path_scans_a_blocked_services_wildcard_entries(conn):
    # A blocked service's entries are 'subscription' rows, and some are wildcard names
    # (common/service_catalog.py); an ordinary list's subscription rows stay unscanned.
    service = _add_category(conn, "Chat")
    conn.execute("UPDATE categories SET service_id = 'chat' WHERE id = ?", (service["id"],))
    _add_category_domain(conn, service["id"], r"a.*b\.chat\.example", source="subscription")
    ordinary = _add_category(conn, "Gambling")
    _add_category_domain(conn, ordinary["id"], r"a.*b\.chat\.example", source="subscription")

    results = matching.find_categories_for_hostname(conn, "cdn.a1b.chat.example")

    assert [(m["category"]["name"], m["pattern"]) for m in results] == [("Chat", r"a.*b\.chat\.example")]


def test_find_categories_for_hostname_combines_fast_and_slow_matches_across_categories(conn):
    literal_cat = _add_category(conn, "Facebook")
    custom_cat = _add_category(conn, "Gambling")
    _add_category_domain(conn, literal_cat["id"], r"shared\.example\.com", source="subscription")
    _add_category_domain(conn, custom_cat["id"], r".*\.example\.com", source="manual")

    results = matching.find_categories_for_hostname(conn, "shared.example.com")

    names = {m["category"]["name"] for m in results}
    assert names == {"Facebook", "Gambling"}


def test_normalize_domain_pattern_strips_all_backslashes():
    assert matching.normalize_domain_pattern(r"app-measurement\.com") == "app-measurement.com"
    assert matching.normalize_domain_pattern(r"app\-measurement\.com") == "app-measurement.com"


def test_normalize_domain_pattern_agrees_across_differently_escaped_spellings():
    # Confirmed live 2026-09-18: re.escape() on this project's Python
    # escapes a literal hyphen (producing "app\-measurement\.com") while a
    # subscription list or a hand-typed override only escapes the dot
    # ("app-measurement\.com") -- both must normalize identically so
    # duplicate-detection (dashboard.py) and rule-exclusion
    # (controller/dns_rules.py) never silently disagree on whether two
    # stored patterns mean the same domain.
    assert matching.normalize_domain_pattern(r"app-measurement\.com") == matching.normalize_domain_pattern(
        r"app\-measurement\.com"
    )


def test_search_off_the_main_thread_matches_and_is_fast():
    """internal #62: the off-main-thread guard used to spawn an interpreter that
    re-imported dashboard.py per pattern (~0.45 s each), so find_domain()
    over a normal domain list took tens of seconds and on a slow box every
    check timed out and returned False. It must return True for a real
    match, quickly, many times over."""
    import matching as matching_module

    rx = matching_module._domain_regex(r"crunchyroll\.com")
    results: dict[str, object] = {}

    def _run():
        start = time.monotonic()
        results["matches"] = [matching_module._search_in_subprocess(rx, "www.crunchyroll.com") for _ in range(20)]
        results["miss"] = matching_module._search_in_subprocess(rx, "example.com")
        results["elapsed"] = time.monotonic() - start

    thread = threading.Thread(target=_run)
    thread.start()
    thread.join(timeout=20)

    assert results["matches"] == [True] * 20
    assert results["miss"] is False
    assert results["elapsed"] < 5.0, f"21 guarded searches took {results['elapsed']:.2f}s"


def test_first_search_after_a_slow_worker_start_still_matches(monkeypatch):
    """Seen in CI 2026-10-16: interpreter startup on a loaded box used to
    eat the first search's 0.5 s budget, so the first search after a
    start or restart timed out and failed closed wrongly. Startup now has
    its own timeout, so a worker that takes longer than the search budget
    to start still answers its first search correctly."""
    slow_start = "import time\ntime.sleep(1.5)\n" + matching._REGEX_WORKER_SOURCE
    monkeypatch.setattr(matching, "_REGEX_WORKER_SOURCE", slow_start)
    worker = matching._RegexWorker()
    try:
        assert worker.search(r"crunchyroll\.com", 0, "www.crunchyroll.com") is True
        assert worker.search(r"crunchyroll\.com", 0, "example.com") is False
    finally:
        if worker._proc is not None:
            worker._proc.kill()


def test_worker_that_never_becomes_ready_fails_closed_and_is_killed(monkeypatch):
    monkeypatch.setattr(matching, "_REGEX_WORKER_SOURCE", "import time\ntime.sleep(30)\n")
    monkeypatch.setattr(matching, "_REGEX_WORKER_STARTUP_TIMEOUT_SECONDS", 0.5)
    worker = matching._RegexWorker()
    start = time.monotonic()
    assert worker.search(r"crunchyroll\.com", 0, "www.crunchyroll.com") is False
    assert time.monotonic() - start < 5.0
    assert worker._proc is None


def _recording_guard(monkeypatch) -> list[str]:
    guarded: list[str] = []
    guard = matching._search_with_timeout

    def recording(rx, text, **kwargs):
        guarded.append(rx.pattern)
        return guard(rx, text, **kwargs)

    monkeypatch.setattr(matching, "_search_with_timeout", recording)
    return guarded


def test_find_domain_skips_the_regex_guard_for_a_plain_domain_and_still_anchors_it(conn, monkeypatch):
    _add_domain(conn, r"my\-site\.example\.com")
    guarded = _recording_guard(monkeypatch)

    assert matching.find_domain(conn, "www.my-site.example.com") is not None
    assert matching.find_domain(conn, "evilmy-site.example.com") is None
    assert guarded == []


def test_find_domain_keeps_the_regex_guard_for_wildcards_raw_regexes_and_bare_dots(conn, monkeypatch):
    _add_domain(conn, r"[a-z0-9_-]*mqtt\.example\.com")
    _add_domain(conn, r"(a+)+\.example\.org")
    _add_domain(conn, "bare.example.net")
    guarded = _recording_guard(monkeypatch)

    assert matching.find_domain(conn, "unlisted.example.edu") is None
    assert len(guarded) == 3


@pytest.mark.parametrize("pattern, host", [
    (r"ads\d{2}\.example\.com", "ads42.example.com"),
    (r"^tracker\.example\.com", "tracker.example.com"),
    (r"stats\.example\.com$", "stats.example.com"),
    (r"cdn\w\.example\.com", "cdn7.example.com"),
    ("plain.example.com", "plain.example.com"),
], ids=["count", "start", "end", "letter-class", "unescaped-dots"])
def test_find_categories_for_hostname_reads_every_kind_of_typed_regex(conn, pattern, host):
    category = _add_category(conn, "Ads")
    _add_category_domain(conn, category["id"], pattern)

    assert [m["pattern"] for m in matching.find_categories_for_hostname(conn, host)] == [pattern]
