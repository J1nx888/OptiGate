"""common/site_policy.py (internal #174): is a site blocked for one device right
now by the household's own rules. The parity tests at the end build the
controller's real DNS rules for the same data and require the same
answer for every device and host."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

import adguard_sync
import db
import identity
from site_policy import Block, SitePolicy

ZONE = "America/New_York"
# A Friday in New York (EDT, UTC-4): 1:00 PM, during School, and 6:00 PM, after it.
DURING_SCHOOL = datetime(2026, 10, 9, 17, 0, tzinfo=timezone.utc)
AFTER_SCHOOL = datetime(2026, 10, 9, 22, 0, tzinfo=timezone.utc)

ALEX_IP, SAM_IP, DEN_IP = "192.168.1.201", "192.168.1.202", "192.168.1.203"


def _now():
    return db.now_iso()


def _one(conn, sql, params=()):
    cursor = conn.execute(sql, params)
    conn.commit()
    return cursor.lastrowid


def _user(conn, name):
    return _one(conn, "INSERT INTO users (username, password_hash, display_name, created_at) VALUES (?, 'x', ?, ?)",
                (name.lower(), name, _now()))


def _device(conn, mac, ip, *, user_id=None, group_id=None):
    device_id = _one(
        conn,
        "INSERT INTO devices (mac_address, label, user_id, group_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, ?, ?, ?, 1, 1, ?)", (mac, mac, user_id, group_id, _now()))
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    return device_id


def _domain(conn, pattern, mode="splice", everyone=0):
    return _one(conn, "INSERT INTO domains (pattern, mode, is_global, created_at) VALUES (?, ?, ?, ?)",
                (pattern, mode, everyone, _now()))


def _category(conn, name, patterns, everyone=0):
    category_id = _one(conn, "INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, ?)",
                       (name, everyone, _now()))
    for pattern in patterns:
        _one(conn, "INSERT INTO category_domains (category_id, pattern, source, created_at) "
                   "VALUES (?, ?, 'subscription', ?)", (category_id, pattern, _now()))
    return category_id


def _schedule(conn, name, start, end, category_id, user_id, days="mon,tue,wed,thu,fri"):
    schedule_id = _one(conn, "INSERT INTO schedules (name, time_zone, created_at) VALUES (?, ?, ?)",
                       (name, ZONE, _now()))
    _one(conn, "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
         (schedule_id, days, start, end))
    _one(conn, "INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (schedule_id, category_id))
    _one(conn, "INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule_id, user_id))
    return schedule_id


def _row(conn, ip):
    return conn.execute(
        "SELECT d.* FROM devices d JOIN device_bindings b ON b.device_id = d.id WHERE b.ipv4_address = ? AND b.active = 1",
        (ip,),
    ).fetchone()


@pytest.fixture
def household(conn):
    """Alex and Sam with a device each, and a shared device in a group."""
    alex, sam = _user(conn, "Alex"), _user(conn, "Sam")
    den = _one(conn, "INSERT INTO groups (name, created_at) VALUES ('Den', ?)", (_now(),))
    _device(conn, "aa:bb:cc:00:00:01", ALEX_IP, user_id=alex)
    _device(conn, "aa:bb:cc:00:00:02", SAM_IP, user_id=sam)
    _device(conn, "aa:bb:cc:00:00:03", DEN_IP, group_id=den)

    # Managed domains: one for Alex only, one for everyone, one trusted.
    private = _domain(conn, r"private\.example")
    _one(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, private))
    _domain(conn, r"everyone\.example", everyone=1)
    _domain(conn, r"cdn\.example", mode="trusted")

    # Games: assigned to Alex. Video: only while Sam's School runs.
    games = _category(conn, "Games", [r"games\.example", r"arcade\.example", r"chess\.example"])
    _one(conn, "INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (games, alex))
    video = _category(conn, "Video", [r"video\.example", r"clips\.example"])
    _schedule(conn, "School", "08:00", "15:00", video, sam)

    # Ads: for everyone, with one of its entries taken back out.
    ads = _category(conn, "Ads", [r"ads\.example", r"tracker\.example"], everyone=1)
    _one(conn, "INSERT INTO category_overrides (category_id, pattern, created_at) VALUES (?, ?, ?)",
         (ads, r"tracker\.example", _now()))

    # Always Allow: arcade.example for Alex, exactly as the category spells it.
    allowed = _one(conn, "INSERT INTO adguard_allowlist (pattern, created_at) VALUES (?, ?)",
                   (r"arcade\.example", _now()))
    _one(conn, "INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (alex, allowed))

    # chess.example is in Games and is also a managed domain, given to Alex.
    chess = _domain(conn, r"chess\.example")
    _one(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, chess))

    return {"alex": alex, "sam": sam}


HOSTS = [
    "private.example", "www.private.example", "everyone.example", "cdn.example", "games.example",
    "play.games.example", "arcade.example", "chess.example", "video.example", "m.clips.example",
    "ads.example", "tracker.example", "unlisted.example", "notgames.example", "example",
]


def _block(conn, ip, host, now=DURING_SCHOOL):
    return SitePolicy(conn).block(_row(conn, ip), host, now)


# ---- one test per cause ----

def test_an_unlisted_site_is_not_blocked(household, conn):
    assert _block(conn, ALEX_IP, "unlisted.example") is None


def test_a_managed_domain_blocks_whoever_was_not_given_it(household, conn):
    assert _block(conn, ALEX_IP, "www.private.example") is None
    assert _block(conn, SAM_IP, "www.private.example") == Block("domain")
    assert _block(conn, DEN_IP, "private.example") == Block("domain")


def test_a_domain_for_everyone_and_a_trusted_one_block_nobody(household, conn):
    for ip in (ALEX_IP, SAM_IP, DEN_IP):
        assert _block(conn, ip, "everyone.example") is None
        assert _block(conn, ip, "cdn.example") is None


def test_a_category_blocks_the_person_it_is_assigned_to_and_names_itself(household, conn):
    assert _block(conn, ALEX_IP, "play.games.example") == Block("category", "Games", "Games")
    assert _block(conn, SAM_IP, "play.games.example") is None


def test_a_category_for_everyone_reaches_a_device_with_no_person(household, conn):
    assert _block(conn, DEN_IP, "ads.example") == Block("category", "Ads", "Ads")


def test_a_schedule_blocks_its_categories_only_while_it_runs_and_names_itself(household, conn):
    during = _block(conn, SAM_IP, "video.example", DURING_SCHOOL)

    assert (during.kind, during.name, during.category) == ("schedule", "School", "Video")
    assert during.schedule_id is not None
    assert _block(conn, SAM_IP, "video.example", AFTER_SCHOOL) is None
    assert _block(conn, ALEX_IP, "video.example", DURING_SCHOOL) is None


def test_a_parents_shift_to_another_schedule_lifts_the_block(household, conn):
    free_time = _one(conn, "INSERT INTO schedules (name, time_zone, created_at) VALUES ('Free time', ?, ?)",
                     (ZONE, _now()))
    _one(conn, "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
         (free_time, household["sam"], "2026-10-09T16:00:00Z", "2026-10-09T18:00:00Z"))

    assert _block(conn, SAM_IP, "video.example", DURING_SCHOOL) is None


def test_an_entry_taken_out_of_a_category_is_not_blocked(household, conn):
    assert _block(conn, ALEX_IP, "tracker.example") is None


def test_always_allow_for_the_exact_entry_lifts_the_block_for_that_person_only(household, conn):
    assert _block(conn, ALEX_IP, "arcade.example") is None

    _one(conn, "INSERT INTO category_users (category_id, user_id) SELECT id, ? FROM categories WHERE name = 'Games'",
         (household["sam"],))
    assert _block(conn, SAM_IP, "arcade.example") == Block("category", "Games", "Games")


def test_a_category_entry_that_is_also_a_managed_domain_follows_the_domains_grants(household, conn):
    """build_category_deny_rules() leaves a device out when the pattern is
    a managed domain it was given."""
    assert _block(conn, ALEX_IP, "chess.example") is None
    assert _block(conn, SAM_IP, "chess.example") == Block("domain")


def test_a_name_that_only_ends_like_a_blocked_one_is_not_blocked(household, conn):
    assert _block(conn, ALEX_IP, "notgames.example") is None


def test_an_orphaned_binding_and_no_device_have_no_rules(household, conn):
    assert SitePolicy(conn).block(None, "games.example") is None
    assert SitePolicy(conn).block({"id": None}, "games.example") is None


def test_no_socket_is_opened_to_answer(household, conn, monkeypatch):
    import socket

    def _refuse(*args, **kwargs):
        raise AssertionError("the site check must never touch the network")

    monkeypatch.setattr(socket, "socket", _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)

    assert _block(conn, ALEX_IP, "games.example") is not None
    assert _block(conn, ALEX_IP, "unlisted.example") is None


def test_youtubes_own_block_check_follows_the_same_rules(household, conn):
    """yt_block asks SitePolicy: a category entry that is also a managed
    domain given to the person does not block YouTube, as the DNS rule
    for that entry leaves the person out."""
    import yt_block

    video = conn.execute("SELECT id FROM categories WHERE name = 'Video'").fetchone()["id"]
    _one(conn, "INSERT INTO category_domains (category_id, pattern, source, created_at) "
               r"VALUES (?, 'youtube\.com', 'subscription', ?)", (video, _now()))
    _one(conn, "INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (video, household["alex"]))
    assert yt_block.block_reason(conn, _row(conn, ALEX_IP)) == ("category", "Video")

    youtube = _domain(conn, r"youtube\.com")
    _one(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (household["alex"], youtube))
    assert yt_block.block_reason(conn, _row(conn, ALEX_IP)) is None
    assert yt_block.block_reason(conn, _row(conn, SAM_IP)) == ("domain", "")


# ---- parity with the controller's rules ----

def _denied_by_the_rules(rules: list[str], ip: str, host: str) -> bool:
    """Whether the controller's deny rules stop `host` for the device at
    `ip`. Its allow rules here only free hosts from AdGuard's own lists."""
    for rule in rules:
        is_allow, body, client_ips, _ = adguard_sync._split_rule(rule)

        if is_allow or not re.search(body, host):
            continue

        if client_ips is None or ip in client_ips:
            return True

    return False


def _rules(conn, now):
    return (
        adguard_sync.build_rules(conn)
        + adguard_sync.build_splice_deny_rules(conn)
        + adguard_sync.build_category_deny_rules(conn, now=now)
    )


@pytest.mark.parametrize("now", [DURING_SCHOOL, AFTER_SCHOOL], ids=["during school", "after school"])
def test_the_answer_is_the_one_the_controllers_dns_rules_give(household, conn, now):
    rules = _rules(conn, now)
    assert rules, "the fixture must produce rules to compare with"

    for ip in (ALEX_IP, SAM_IP, DEN_IP):
        for host in HOSTS:
            by_rules = _denied_by_the_rules(rules, ip, host)
            by_policy = SitePolicy(conn).block(_row(conn, ip), host, now) is not None

            assert by_policy == by_rules, f"{host} for {ip}: rules say {by_rules}, SitePolicy says {by_policy}"


def test_parity_holds_under_a_parents_shift(household, conn):
    free_time = _one(conn, "INSERT INTO schedules (name, time_zone, created_at) VALUES ('Free time', ?, ?)",
                     (ZONE, _now()))
    _one(conn, "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
         (free_time, household["sam"], "2026-10-09T16:00:00Z", "2026-10-09T18:00:00Z"))
    rules = _rules(conn, DURING_SCHOOL)

    for host in HOSTS:
        by_policy = SitePolicy(conn).block(_row(conn, SAM_IP), host, DURING_SCHOOL) is not None
        assert by_policy == _denied_by_the_rules(rules, SAM_IP, host), host


def test_the_parity_check_itself_sees_blocks_and_passes(household, conn):
    """Guards the comparison: it must find both answers in the fixture."""
    rules = _rules(conn, DURING_SCHOOL)
    answers = {_denied_by_the_rules(rules, ip, host) for ip in (ALEX_IP, SAM_IP, DEN_IP) for host in HOSTS}

    assert answers == {True, False}
