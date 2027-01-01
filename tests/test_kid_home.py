"""dashboard/services/kid_home.py and dashboard/kids_page.py (internal #174):
what one device may know about itself. The Kids Dashboard's Home screen
and the Troubleshooting Page both read it."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import db
import identity
import schedule_eval
from kids_front import KidsFront
from services import dns_explain, kid_home
from services import report
from services.kid_home import (
    KidDevice, KidHome, KidRequests, KidsDashboardLink, NowAndNext, ServiceTiles, SiteAddress, SiteCheck,
)
from services.result import ServiceError
from test_integration_registry import _with_example_site

MAC = "aa:bb:cc:dd:ee:20"
IP = "127.0.0.1"
ZONE = "America/New_York"
# A Friday, 1:00 PM in New York (EDT, UTC-4).
FRIDAY_1PM = datetime(2026, 10, 9, 17, 0, tzinfo=timezone.utc)


def _person(conn, name="Alex", username="kid1", **columns):
    user_id = conn.execute(
        "INSERT INTO users (username, password_hash, display_name, created_at) VALUES (?, 'x', ?, ?)",
        (username, name, db.now_iso()),
    ).lastrowid
    for column, value in columns.items():
        conn.execute(f"UPDATE users SET {column} = ? WHERE id = ?", (value, user_id))
    conn.commit()
    return user_id


def _device(conn, *, user_id=None, group_id=None, label="Tablet", mac=MAC, ip=IP, **columns):
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, group_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, ?, ?, ?, 1, 1, ?)", (mac, label, user_id, group_id, db.now_iso()),
    ).lastrowid
    for column, value in columns.items():
        conn.execute(f"UPDATE devices SET {column} = ? WHERE id = ?", (value, device_id))
    conn.commit()
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    return device_id


def _schedule(conn, name, windows, *, user_id=None, blocks=(), lockout=0, everyone=0, fallback=0):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, is_fallback, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)", (name, ZONE, lockout, everyone, fallback, db.now_iso()),
    ).lastrowid
    for days, start, end in windows:
        conn.execute(
            "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
            (schedule_id, days, start, end),
        )
    if user_id is not None:
        conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule_id, user_id))
    for category in blocks:
        category_id = conn.execute(
            "INSERT INTO categories (name, created_at) VALUES (?, ?)", (category, db.now_iso()),
        ).lastrowid
        conn.execute(
            "INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (schedule_id, category_id),
        )
    conn.commit()
    return schedule_id


def _rules(conn, now=FRIDAY_1PM):
    return NowAndNext(conn, KidDevice.at(conn, IP), now).to_json()


WEEKDAYS = "mon,tue,wed,thu,fri"
EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"


# ---- the device ----

def test_an_address_nobody_holds_is_no_device(conn):
    assert KidDevice.at(conn, IP) is None
    assert KidDevice.at(conn, None) is None
    assert KidHome(conn, IP).to_json() == {"known": False}


def test_a_device_knows_its_person_its_name_and_that_it_is_filtered(conn):
    _device(conn, user_id=_person(conn))
    device = KidDevice.at(conn, IP)

    assert (device.person, device.name, device.group, device.status) == ("Alex", "Tablet", None, "filtered")


def test_a_device_without_a_label_or_a_person(conn):
    _device(conn, label=None)
    device = KidDevice.at(conn, IP)

    assert (device.person, device.user_id, device.name) == (None, None, "Unnamed device")


@pytest.mark.parametrize("columns,status", [
    ({"ignored": 1}, kid_home.STATUS_NOT_FILTERED),
    ({"quarantined_at": "2026-10-09T10:00:00Z"}, kid_home.STATUS_PAUSED),
    ({"is_authenticated": 0}, kid_home.STATUS_SIGNING_IN),
    # An ignored device is never paused: the firewall never drops it.
    ({"ignored": 1, "quarantined_at": "2026-10-09T10:00:00Z"}, kid_home.STATUS_NOT_FILTERED),
])
def test_a_devices_own_flags_decide_its_status(conn, columns, status):
    _device(conn, **columns)

    assert KidDevice.at(conn, IP).status == status


def test_a_device_in_an_ignored_group_is_not_filtered(conn):
    group_id = conn.execute(
        "INSERT INTO groups (name, ignored, created_at) VALUES ('Parents', 1, ?)", (db.now_iso(),),
    ).lastrowid
    _device(conn, group_id=group_id)
    device = KidDevice.at(conn, IP)

    assert (device.group, device.status) == ("Parents", kid_home.STATUS_NOT_FILTERED)


def test_a_paused_person_or_house_pauses_the_device_as_the_controller_does(conn):
    device_id = _device(conn, user_id=_person(conn, paused_at="2026-10-09T10:00:00Z"))
    assert KidDevice.at(conn, IP).status == kid_home.STATUS_PAUSED

    conn.execute("UPDATE users SET paused_at = NULL")
    assert KidDevice.at(conn, IP).status == kid_home.STATUS_FILTERED

    db.set_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, "2026-10-09T10:00:00Z")
    assert KidDevice.at(conn, IP).status == kid_home.STATUS_PAUSED

    # The device that paused the house stays online (internal #76).
    db.set_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, str(device_id))
    assert KidDevice.at(conn, IP).status == kid_home.STATUS_FILTERED


# ---- now and next ----

def test_an_active_schedule_says_what_it_blocks_when_it_ends_and_what_follows(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id, blocks=("Video", "Games"))
    _schedule(conn, "Free time", [(WEEKDAYS, "15:00", "20:00")], user_id=user_id)

    assert _rules(conn) == {
        "now": {"kind": "schedules", "schedules": [{"name": "School", "blocks": ["Games", "Video"]}]},
        "holiday": None,
        "shifted": False,
        # 3:00 PM in New York.
        "until": "2026-10-09T19:00:00Z",
        "next": {"kind": "schedules", "schedules": [{"name": "Free time", "blocks": []}]},
    }


def test_nothing_active_names_the_next_schedule_to_start(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "Homework", [(WEEKDAYS, "16:00", "17:00")], user_id=user_id)
    rules = _rules(conn)

    assert rules["now"] == {"kind": "none", "schedules": []}
    assert rules["until"] == "2026-10-09T20:00:00Z"
    assert rules["next"]["schedules"] == [{"name": "Homework", "blocks": []}]


def test_no_schedules_at_all_means_nothing_changes(conn):
    _device(conn, user_id=_person(conn))

    assert _rules(conn) == {"now": {"kind": "none", "schedules": []}, "holiday": None, "shifted": False,
                            "until": None, "next": None}


def test_a_schedule_that_ends_with_nothing_after_it(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    rules = _rules(conn)

    assert rules["until"] == "2026-10-09T19:00:00Z" and rules["next"] == {"kind": "none", "schedules": []}


def test_a_window_that_does_not_run_today_is_not_the_next_change(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "Weekend chores", [("sat,sun", "12:00", "13:00")], user_id=user_id)
    rules = _rules(conn)

    # Saturday noon is the change. Friday noon, also a change point, is not one.
    assert rules["until"] == "2026-10-10T16:00:00Z"
    assert _rules(conn, FRIDAY_1PM - timedelta(hours=2))["until"] is None


def test_a_lockout_is_announced_before_it_starts_and_named_while_it_runs(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "Bedtime", [(EVERY_DAY, "21:00", "07:00")], user_id=user_id, lockout=1)

    before = _rules(conn)
    assert before["now"]["kind"] == "none" and before["until"] == "2026-10-10T01:00:00Z"
    assert before["next"] == {"kind": "lockout", "schedules": [{"name": "Bedtime", "blocks": []}]}

    # 11:00 PM: across midnight, it ends at 7:00 AM the next morning.
    during = _rules(conn, FRIDAY_1PM + timedelta(hours=10))
    assert during["now"] == {"kind": "lockout", "schedules": [{"name": "Bedtime", "blocks": []}]}
    assert during["until"] == "2026-10-10T11:00:00Z"


def test_a_lockout_hides_the_ordinary_schedules_running_beside_it(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "Quiet time", [(EVERY_DAY, "12:00", "14:00")], user_id=user_id, lockout=1)
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    rules = _rules(conn)

    assert rules["now"] == {"kind": "lockout", "schedules": [{"name": "Quiet time", "blocks": []}]}
    assert rules["until"] == "2026-10-09T18:00:00Z"
    assert rules["next"]["schedules"] == [{"name": "School", "blocks": []}]


def test_a_parents_shift_replaces_the_schedule_until_it_expires(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    free_time = _schedule(conn, "Free time", [(WEEKDAYS, "15:00", "20:00")], user_id=user_id)
    conn.execute(
        "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (free_time, user_id, "2026-10-09T16:30:00Z", "2026-10-09T18:15:00Z"),
    )
    conn.commit()
    rules = _rules(conn)

    assert rules["shifted"] is True
    assert rules["now"]["schedules"] == [{"name": "Free time", "blocks": []}]
    # The shift ends at 2:15 PM, and School is still running then.
    assert rules["until"] == "2026-10-09T18:15:00Z"
    assert rules["next"]["schedules"] == [{"name": "School", "blocks": []}]


def test_a_fallback_schedule_fills_the_time_between_the_others(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    _schedule(conn, "Everyday", [(EVERY_DAY, "00:00", "00:00")], user_id=user_id, fallback=1)
    rules = _rules(conn)

    assert rules["now"]["schedules"] == [{"name": "School", "blocks": []}]
    assert rules["next"]["schedules"] == [{"name": "Everyday", "blocks": []}]


def test_another_persons_schedule_is_never_shown(conn):
    _device(conn, user_id=_person(conn))
    _schedule(conn, "Sams school", [(WEEKDAYS, "08:00", "15:00")], user_id=_person(conn, "Sam", "kid2"))

    assert _rules(conn)["now"] == {"kind": "none", "schedules": []}


def test_a_schedule_for_everyone_applies(conn):
    _device(conn, user_id=_person(conn))
    _schedule(conn, "House rules", [(EVERY_DAY, "06:00", "22:00")], everyone=1)

    assert _rules(conn)["now"]["schedules"] == [{"name": "House rules", "blocks": []}]


def test_on_a_holiday_the_device_names_it_and_its_weekend_hours_apply(conn):
    """internal #276: a Snow Day (as Sunday) on a Friday turns School off, and
    the Kids Dashboard is told which holiday it is."""
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id, blocks=("Games",))
    holiday_id = conn.execute(
        "INSERT INTO holidays (name, day_type, is_global, created_at) VALUES ('Snow Day', 'sun', 1, ?)",
        (db.now_iso(),),
    ).lastrowid
    conn.execute(
        "INSERT INTO holiday_dates (holiday_id, start_date, end_date, yearly, created_at) "
        "VALUES (?, '2026-10-09', '2026-10-09', 0, ?)", (holiday_id, db.now_iso()),
    )
    conn.commit()
    rules = _rules(conn)

    assert rules["holiday"] == {"id": holiday_id, "name": "Snow Day", "day_type": "sun"}
    assert rules["now"] == {"kind": "none", "schedules": []}


def test_no_holiday_today_is_none(conn):
    _device(conn, user_id=_person(conn))

    assert _rules(conn)["holiday"] is None


def test_a_paused_device_has_no_end_time_and_an_ignored_one_no_schedule(conn):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id, quarantined_at="2026-10-09T10:00:00Z")
    _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    assert _rules(conn) == {"now": {"kind": "paused", "schedules": []}, "holiday": None, "shifted": False,
                            "until": None, "next": None}

    conn.execute("UPDATE devices SET quarantined_at = NULL, ignored = 1 WHERE id = ?", (device_id,))
    assert _rules(conn)["now"] == {"kind": "not_filtered", "schedules": []}


def test_change_points_are_every_start_end_and_midnight_in_the_schedules_own_zone():
    windows = [{"days_of_week": "fri", "start_time": "08:00", "end_time": "15:00"}]
    points = schedule_eval.change_points(windows, ZONE, FRIDAY_1PM, timedelta(hours=24))

    assert [point.strftime("%d %H:%M") for point in points] == ["09 19:00", "10 04:00", "10 12:00"]
    assert all(point.tzinfo is not None for point in points)
    assert schedule_eval.change_points([], ZONE, FRIDAY_1PM, timedelta(hours=24)) == [
        datetime(2026, 10, 10, 4, 0, tzinfo=timezone.utc)]


# ---- the tiles ----

def _youtube_on(conn, user_id):
    db.set_setting(conn, "yt_enabled", "1")
    conn.execute("UPDATE users SET youtube_stage = 'curated' WHERE id = ?", (user_id,))
    conn.commit()


def _tiles(conn):
    return ServiceTiles(conn, KidDevice.at(conn, IP)).to_json()


def test_only_services_switched_on_for_this_person_get_a_tile(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    assert _tiles(conn) == []

    _youtube_on(conn, user_id)
    assert _tiles(conn) == [{
        "key": "youtube", "name": "YouTube", "content_type": "video", "url": "/watch", "external": False,
        "blocked": None, "new": 0,
    }]

    conn.execute("UPDATE users SET youtube_stage = NULL")
    assert _tiles(conn) == [], "switched off for this person"


def test_a_watch_page_tile_opens_its_own_tab():
    # YouTube's is the page's first tab; any other opens its own (WatchApp
    # reads the fragment).
    assert ServiceTiles.watch_url("youtube") == "/watch"
    assert ServiceTiles.watch_url("exampletv") == "/watch#exampletv"


def test_a_service_on_for_someone_else_gives_no_tile(conn):
    _device(conn, user_id=_person(conn))
    _youtube_on(conn, _person(conn, "Sam", "kid2"))

    assert _tiles(conn) == []


def test_a_device_without_a_person_or_not_filtered_has_no_tiles(conn):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    _youtube_on(conn, user_id)

    conn.execute("UPDATE devices SET quarantined_at = '2026-10-09T10:00:00Z' WHERE id = ?", (device_id,))
    assert _tiles(conn) == []

    conn.execute("UPDATE devices SET quarantined_at = NULL, user_id = NULL WHERE id = ?", (device_id,))
    assert _tiles(conn) == []


def test_a_service_that_is_blocked_right_now_says_why(conn, monkeypatch):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _youtube_on(conn, user_id)
    monkeypatch.setattr(kid_home.yt_block, "block_reason", lambda conn, device: ("schedule", "School"))

    assert _tiles(conn)[0]["blocked"] == {"kind": "schedule", "name": "School"}


# ---- the page and its API ----

def test_home_answers_for_the_callers_own_device_only(api_client, conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _device(conn, user_id=_person(conn, "Sam", "kid2"), label="Sams phone", mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    _schedule(conn, "School", [(EVERY_DAY, "00:00", "00:00")], user_id=user_id)
    response = api_client.get("/kids/api/v1/home")
    body = response.get_json()

    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert body["known"] and body["person"] == "Alex"
    assert body["device"] == {"name": "Tablet", "status": "filtered", "group": None}
    assert body["rules"]["now"]["schedules"] == [{"name": "School", "blocks": []}]
    assert body["time_zone"] == "UTC" and body["tiles"] == []
    assert "Sam" not in response.get_data(as_text=True)
    assert "mac" not in response.get_data(as_text=True).lower()


def test_home_takes_no_device_or_person_from_the_request(api_client, conn):
    _device(conn, user_id=_person(conn))
    _device(conn, user_id=_person(conn, "Sam", "kid2"), mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")

    for url in ("/kids/api/v1/home?ip=192.168.1.200", "/kids/api/v1/home?user_id=2&device_id=2"):
        assert api_client.get(url).get_json()["person"] == "Alex"

    spoofed = api_client.get("/kids/api/v1/home", headers={"X-Forwarded-For": "192.168.1.200"})
    assert spoofed.get_json()["person"] == "Alex"


def test_home_for_an_unknown_device_says_only_that(api_client, conn):
    assert api_client.get("/kids/api/v1/home").get_json() == {"known": False}


def test_the_kids_page_has_its_own_strict_policy(api_app, api_client, tmp_path):
    import kids_page

    assert api_client.get("/kids").status_code == 503

    dist = tmp_path / "spa_dist"
    dist.mkdir(exist_ok=True)
    (dist / "kids.html").write_text("<!doctype html><title>OptiGate Kids Dashboard</title>")
    response = api_client.get("/kids")

    assert response.status_code == 200 and "Kids Dashboard" in response.get_data(as_text=True)
    assert response.headers["Content-Security-Policy"] == kids_page.KIDS_CSP
    assert "script-src 'self'" in kids_page.KIDS_CSP and "frame-ancestors 'none'" in kids_page.KIDS_CSP
    assert "frame-src" not in kids_page.KIDS_CSP and "unsafe-eval" not in kids_page.KIDS_CSP
    assert response.headers["Cache-Control"].startswith("no-store")
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_the_kids_page_and_api_answer_through_the_kids_front(api_client):
    mark = {KidsFront.HEADER: KidsFront.KIDS}

    assert api_client.get("/kids", headers=mark).status_code == 503
    assert api_client.get("/kids/api/v1/home", headers=mark).status_code == 200


def test_the_kids_page_on_the_admin_port_leads_to_the_kids_origin(api_client):
    response = api_client.get("/kids", headers={KidsFront.HEADER: KidsFront.ADMIN})

    assert response.status_code == 302 and response.headers["Location"] == "https://optigate.home/kids"


# ---- the address a child types ----

@pytest.mark.parametrize("typed,host", [
    ("example.com", "example.com"),
    ("  https://www.Example.com/games/1?x=y#top ", "www.example.com"),
    ("example.com:8443/path", "example.com"),
    ("EXAMPLE.org.", "example.org"),
    ("ftp://files.example.net", "files.example.net"),
    ("bücher.example", "xn--bcher-kva.example"),
    ("m.clips.example?autoplay=1", "m.clips.example"),
])
def test_only_the_host_name_is_kept(typed, host):
    assert SiteAddress(typed).host == host


@pytest.mark.parametrize("typed", [
    "", "   ", "localhost", "games", "192.168.1.1", "http://192.168.1.1/admin", "[::1]", "a b.com",
    "http://user:pw@evil.example", "ex_ample.com", "-bad.example", "bad-.example", "javascript:alert(1)",
    "exa mple.com", "example..com", "x" * 64 + ".example", ("a." * 130) + "example", "e" * 3000 + ".com",
    "<script>.example", "example.com/\nHost: evil",
])
def test_anything_that_is_not_a_site_name_is_refused(typed):
    with pytest.raises(ServiceError) as refusal:
        SiteAddress(typed)

    assert refusal.value.code == "kids.check.not_a_site" and refusal.value.field == "site"


# ---- the site check ----

def _checked(conn, site, now=FRIDAY_1PM):
    return SiteCheck(conn, KidDevice.at(conn, IP), now).check(site)


def _category(conn, name, pattern, *, user_id=None):
    category_id = conn.execute(
        "INSERT INTO categories (name, created_at) VALUES (?, ?)", (name, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (category_id, pattern, db.now_iso()),
    )
    if user_id is not None:
        conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category_id, user_id))
    conn.commit()
    return category_id


def _gate(conn, schedule_id, category_id):
    conn.execute(
        "INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (schedule_id, category_id),
    )
    conn.commit()


def test_an_unlisted_site_is_allowed_and_the_answer_names_only_the_host(conn):
    _device(conn, user_id=_person(conn))

    assert _checked(conn, "https://Unlisted.example/a/b") == {
        "host": "unlisted.example", "enforced": False, "lists_checked": False, "verdict": "allowed", "cause": None,
        "until": None,
    }


def test_a_category_block_names_the_category(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _category(conn, "Games", r"games\.example", user_id=user_id)
    answer = _checked(conn, "play.games.example")

    assert answer["verdict"] == "blocked"
    assert answer["cause"] == {"kind": "category", "name": "Games", "category": "Games"}


def test_a_schedule_block_says_what_is_blocked_and_when_it_ends(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    school = _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    _gate(conn, school, _category(conn, "Video", r"video\.example"))
    answer = _checked(conn, "video.example")

    assert answer["verdict"] == "blocked_now"
    assert answer["cause"] == {"kind": "schedule", "name": "School", "category": "Video"}
    assert answer["until"] == "2026-10-09T19:00:00Z"
    assert _checked(conn, "video.example", FRIDAY_1PM + timedelta(hours=3))["verdict"] == "allowed"


def test_a_schedule_that_runs_all_day_every_day_has_no_end_to_name(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    always = _schedule(conn, "House rules", [(EVERY_DAY, "00:00", "00:00")], user_id=user_id)
    _gate(conn, always, _category(conn, "Video", r"video\.example"))
    answer = _checked(conn, "video.example")

    assert (answer["verdict"], answer["until"]) == ("blocked_now", None)


def test_a_managed_domain_the_person_was_not_given_is_blocked(conn):
    _device(conn, user_id=_person(conn))
    conn.execute(
        "INSERT INTO domains (pattern, mode, created_at) VALUES ('private\\.example', 'splice', ?)", (db.now_iso(),),
    )
    conn.commit()

    assert _checked(conn, "private.example")["cause"] == {"kind": "domain", "name": "", "category": ""}


def test_a_site_with_show_rules_needs_the_certificate_on_a_device_without_it(conn):
    device_id = _device(conn, user_id=_person(conn))
    conn.execute(
        "INSERT INTO domains (pattern, mode, is_global, created_at) VALUES ('shows\\.example', 'bump', 1, ?)",
        (db.now_iso(),),
    )
    conn.commit()
    assert _checked(conn, "shows.example")["verdict"] == "allowed"

    conn.execute("UPDATE devices SET bump_enabled = 0 WHERE id = ?", (device_id,))
    conn.commit()
    answer = _checked(conn, "shows.example")
    assert (answer["verdict"], answer["cause"]["kind"]) == ("blocked", "needs_certificate")


def test_youtube_points_to_the_watch_page_only_for_a_person_it_is_switched_on_for(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    assert _checked(conn, "youtube.com")["verdict"] == "allowed"

    _youtube_on(conn, user_id)
    answer = _checked(conn, "https://www.youtube.com/watch?v=abc")
    assert (answer["verdict"], answer["service"], answer["url"]) == ("watch_page", "YouTube", "/watch")
    assert _checked(conn, "notyoutube.com")["verdict"] == "allowed"


def test_a_sites_denied_host_is_blocked_only_for_a_person_it_is_switched_on_for(conn, monkeypatch):
    entry = _with_example_site(monkeypatch)
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    db.set_setting(conn, entry.enabled_setting, "1")
    assert _checked(conn, "chat.example.net")["verdict"] == "allowed"

    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES (?, ?)", (entry.key, user_id))
    conn.commit()
    answer = _checked(conn, "https://chat.example.net/room")
    assert (answer["verdict"], answer["cause"]["kind"]) == ("blocked", "safety_filter")
    assert _checked(conn, "sub.chat.example.net")["verdict"] == "allowed"

    db.set_setting(conn, entry.enabled_setting, "0")
    assert _checked(conn, "chat.example.net")["verdict"] == "allowed"


def test_a_block_on_youtube_itself_wins_over_the_watch_page_pointer(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _youtube_on(conn, user_id)
    _category(conn, "Video", r"youtube\.com", user_id=user_id)

    assert _checked(conn, "www.youtube.com")["cause"]["kind"] == "category"


def test_a_paused_device_a_lockout_and_an_ignored_device(conn):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    _category(conn, "Games", r"games\.example", user_id=user_id)
    _schedule(conn, "Quiet time", [(EVERY_DAY, "12:00", "14:00")], user_id=user_id, lockout=1)

    lockout = _checked(conn, "unlisted.example")
    assert lockout["verdict"] == "blocked_now"
    assert lockout["cause"] == {"kind": "lockout", "name": "Quiet time", "category": ""}
    assert lockout["until"] == "2026-10-09T18:00:00Z"

    conn.execute("UPDATE devices SET quarantined_at = ? WHERE id = ?", (db.now_iso(), device_id))
    paused = _checked(conn, "unlisted.example")
    assert (paused["verdict"], paused["cause"]["kind"], paused["until"]) == ("blocked", "paused", None)

    conn.execute("UPDATE devices SET quarantined_at = NULL, ignored = 1 WHERE id = ?", (device_id,))
    assert _checked(conn, "games.example")["verdict"] == "not_filtered"


def test_the_answer_never_names_who_else_a_site_is_for_or_what_else_a_category_holds(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    sam = _person(conn, "Sam", "kid2")
    category_id = _category(conn, "Games", r"games\.example", user_id=user_id)
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, 'secretlist\\.example', 'manual', ?)",
        (category_id, db.now_iso()),
    )
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category_id, sam))
    conn.commit()
    text = str(_checked(conn, "games.example"))

    assert "Sam" not in text and "secretlist" not in text


# ---- the household's lists, as the DNS App explains them (internal #208) ----

ADULT_LIST = 77
SAFETY_LIST = 1


class FakeLists:
    """The DNS App's explain query as the site check sees it: `blocked` maps a host to what blocks it,
    ADULT_LIST (the Adult category) or SAFETY_LIST (a filter list)."""

    def __init__(self, conn, monkeypatch, blocked=None, down=False):
        self.blocked = blocked or {}
        self.down = down
        self.asked = []
        self._adult = conn.execute(
            "INSERT INTO categories (name, subscription_url, created_at) VALUES ('Adult', ?, ?)",
            ("https://lists.example/adult.txt", db.now_iso()),
        ).lastrowid
        conn.commit()
        monkeypatch.setattr(dns_explain.ExplainLookup, "from_env", lambda timeout=None: self)

    def ask(self, request, client):
        self.asked.append((request.name, client.address))

        if self.down:
            raise OSError("the DNS server didn't answer")

        head = [b"v=1", b"policy=none", b"name=" + request.name.encode(), b"qtype=A", b"client=127.0.0.1"]
        if self.blocked.get(request.name) == ADULT_LIST:
            return head + [b"kind=block", b"step=5", b"reason=dns_category_deny", b"category=%d" % self._adult]
        if self.blocked.get(request.name) == SAFETY_LIST:
            return head + [b"kind=block", b"step=11", b"reason=dns_native_filter_deny", b"list=1"]
        return head + [b"kind=allow", b"step=13"]


def _checked_with_lists(conn, site):
    lists = kid_home.FilterLists(conn, IP)

    return SiteCheck(conn, KidDevice.at(conn, IP), FRIDAY_1PM, lists).check(site)


def test_a_site_only_a_safety_filter_blocks_is_blocked_and_cannot_be_asked_for(conn, monkeypatch):
    _device(conn, user_id=_person(conn))
    app = FakeLists(conn, monkeypatch, {"ads.example": SAFETY_LIST})
    answer = _checked_with_lists(conn, "ads.example")

    assert (answer["verdict"], answer["cause"]["kind"], answer["lists_checked"]) == ("blocked", "safety_filter", True)
    assert app.asked == [("ads.example", IP)]
    assert _kid_requests(conn).ask_state(answer) is None

    with pytest.raises(ServiceError) as refused:
        _kid_requests(conn).ask_for_site("ads.example")

    assert refused.value.code == "kids.ask.cannot"


def test_a_site_in_a_category_list_names_the_category_and_can_be_asked_for(conn, monkeypatch):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    FakeLists(conn, monkeypatch, {"adult.example": ADULT_LIST})
    answer = _checked_with_lists(conn, "adult.example")

    assert answer["verdict"] == "blocked"
    assert answer["cause"] == {"kind": "category", "name": "Adult", "category": "Adult"}
    assert _kid_requests(conn).ask_state(answer) == "can"

    assert _kid_requests(conn).ask_for_site("adult.example") == {"site": "adult.example", "ask": "waiting"}
    row = conn.execute("SELECT * FROM access_log WHERE domain = 'adult.example'").fetchone()
    assert (row["reason"], row["block_source"], row["asked_from_kids"], row["device_id"]) == (
        "dns_category_deny", "Adult", 1, device_id)
    assert row["approval_requested_at"] is not None


def test_a_site_nothing_blocks_is_allowed_after_the_lists_were_asked(conn, monkeypatch):
    _device(conn, user_id=_person(conn))
    app = FakeLists(conn, monkeypatch)
    answer = _checked_with_lists(conn, "fine.example")

    assert (answer["verdict"], answer["cause"], answer["lists_checked"]) == ("allowed", None, True)
    assert app.asked == [("fine.example", IP)]


def test_when_the_dns_app_does_not_answer_the_check_says_it_could_not_check(conn, monkeypatch):
    _device(conn, user_id=_person(conn))
    FakeLists(conn, monkeypatch, down=True)
    answer = _checked_with_lists(conn, "fine.example")

    assert (answer["verdict"], answer["cause"]) == ("unknown", None)
    assert _kid_requests(conn).ask_state(answer) is None

    with pytest.raises(ServiceError):
        _kid_requests(conn).ask_for_site("fine.example")


def test_the_households_own_rules_answer_without_asking_the_dns_app(conn, monkeypatch):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _category(conn, "Games", r"games\.example", user_id=user_id)
    app = FakeLists(conn, monkeypatch, down=True)
    answer = _checked_with_lists(conn, "games.example")

    assert (answer["verdict"], answer["cause"]["name"]) == ("blocked", "Games")
    assert app.asked == []


def test_a_device_that_is_not_filtered_or_is_paused_is_not_put_to_the_dns_app(conn, monkeypatch):
    device_id = _device(conn, user_id=_person(conn), ignored=1)
    app = FakeLists(conn, monkeypatch, {"ads.example": SAFETY_LIST})

    assert _checked_with_lists(conn, "ads.example")["verdict"] == "not_filtered"

    conn.execute("UPDATE devices SET ignored = 0, quarantined_at = ? WHERE id = ?", (db.now_iso(), device_id))
    conn.commit()

    assert _checked_with_lists(conn, "ads.example")["cause"]["kind"] == "paused"
    assert app.asked == []


def test_the_answer_a_child_is_sent_is_exactly_this_text(conn, monkeypatch):
    """The admin's own check reads more from the same decision
    (services/site_check.py); none of it may reach a child."""
    entry = _with_example_site(monkeypatch)
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    FakeLists(conn, monkeypatch, {"adult.example": ADULT_LIST, "ads.example": SAFETY_LIST})
    _youtube_on(conn, user_id)
    db.set_setting(conn, entry.enabled_setting, "1")
    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES (?, ?)", (entry.key, user_id))
    _category(conn, "Games", r"games\.example", user_id=user_id)
    school = _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=user_id)
    _gate(conn, school, _category(conn, "Video", r"video\.example"))
    conn.execute(
        "INSERT INTO domains (pattern, mode, created_at) VALUES ('private\\.example', 'splice', ?)", (db.now_iso(),),
    )
    conn.commit()

    def sent(site):
        return json.dumps(_checked_with_lists(conn, site)).partition('"lists_checked": true, ')[2]

    assert sent("fine.example") == '"verdict": "allowed", "cause": null, "until": null}'
    assert sent("games.example") == (
        '"verdict": "blocked", "cause": {"kind": "category", "name": "Games", "category": "Games"}, "until": null}')
    assert sent("video.example") == (
        '"verdict": "blocked_now", "cause": {"kind": "schedule", "name": "School", "category": "Video"}, '
        '"until": "2026-10-09T19:00:00Z"}')
    assert sent("private.example") == (
        '"verdict": "blocked", "cause": {"kind": "domain", "name": "", "category": ""}, "until": null}')
    assert sent("adult.example") == (
        '"verdict": "blocked", "cause": {"kind": "category", "name": "Adult", "category": "Adult"}, "until": null}')
    assert sent("ads.example") == (
        '"verdict": "blocked", "cause": {"kind": "safety_filter", "name": "", "category": ""}, "until": null}')
    assert sent("chat.example.net") == (
        '"verdict": "blocked", "cause": {"kind": "safety_filter", "name": "", "category": ""}, "until": null}')
    assert sent("youtube.com") == (
        '"verdict": "watch_page", "cause": null, "until": null, "service": "YouTube", "url": "/watch"}')

    _schedule(conn, "Quiet time", [(EVERY_DAY, "12:00", "14:00")], user_id=user_id, lockout=1)
    assert sent("fine.example") == (
        '"verdict": "blocked_now", "cause": {"kind": "lockout", "name": "Quiet time", "category": ""}, '
        '"until": "2026-10-09T18:00:00Z"}')

    conn.execute("UPDATE devices SET quarantined_at = ? WHERE id = ?", (db.now_iso(), device_id))
    assert sent("fine.example") == (
        '"verdict": "blocked", "cause": {"kind": "paused", "name": "", "category": ""}, "until": null}')


def test_recently_blocked_keeps_a_category_lists_block_while_the_dns_app_still_blocks_it(conn, monkeypatch):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    FakeLists(conn, monkeypatch, {"adult.example": ADULT_LIST})
    row_id = _denied(conn, device_id, "adult.example", user_id=user_id, source="Adult")
    _denied(conn, device_id, "allowed-since.example", user_id=user_id, source="Adult")
    _denied(conn, device_id, "ads.example", "dns_native_filter_deny", user_id=user_id, source="AdGuard DNS filter")
    recent = _kid_requests(conn).to_json()["recent"]

    assert [(item["id"], item["site"], item["cause"], item["ask"]) for item in recent] == [
        (row_id, "adult.example", {"kind": "category", "name": "Adult"}, "can"),
    ]
    assert _kid_requests(conn).ask_for_recent(row_id) == {"site": "adult.example", "ask": "waiting"}


def test_recently_blocked_leaves_list_blocks_out_when_the_dns_app_does_not_answer(conn, monkeypatch):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    _category(conn, "Games", r"games\.example", user_id=user_id)
    app = FakeLists(conn, monkeypatch, down=True)
    _denied(conn, device_id, "adult.example", user_id=user_id, source="Adult")
    _denied(conn, device_id, "other.example", user_id=user_id, source="Adult", minutes_ago=6)
    games = _denied(conn, device_id, "games.example", user_id=user_id, source="Games", minutes_ago=7)
    recent = _kid_requests(conn).to_json()["recent"]

    assert [item["id"] for item in recent] == [games]
    assert len(app.asked) == 1


# ---- the check endpoint ----

MARKED = {"X-OptiGate-Kids": "1"}


@pytest.fixture(autouse=True)
def _a_fresh_check_budget():
    import kids_page

    kids_page._CHECK_LIMITER.clear("127.0.0.1")
    yield
    kids_page._CHECK_LIMITER.clear("127.0.0.1")


def test_check_answers_for_the_callers_own_device(api_client, conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    _category(conn, "Games", r"games\.example", user_id=user_id)
    response = api_client.post("/kids/api/v1/check", json={"site": "games.example"}, headers=MARKED)

    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.get_json()["cause"]["name"] == "Games"


def test_check_takes_no_device_or_person_from_the_request(api_client, conn, monkeypatch):
    alex = _person(conn)
    _device(conn, user_id=alex)
    sam = _person(conn, "Sam", "kid2")
    _device(conn, user_id=sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    _category(conn, "Games", r"games\.example", user_id=sam)
    app = FakeLists(conn, monkeypatch)
    body = {"site": "games.example", "user_id": sam, "ip": "192.168.1.200", "device_id": 2}
    response = api_client.post("/kids/api/v1/check?user_id=2", json=body, headers=MARKED)

    assert response.get_json()["verdict"] == "allowed"
    assert app.asked == [("games.example", IP)]


def test_check_refuses_a_request_another_site_could_send(api_client, conn):
    _device(conn, user_id=_person(conn))

    form = api_client.post("/kids/api/v1/check", data={"site": "games.example"})
    unmarked = api_client.post("/kids/api/v1/check", json={"site": "games.example"})
    text = api_client.post("/kids/api/v1/check", data='{"site":"games.example"}', content_type="text/plain",
                           headers=MARKED)

    for response in (form, unmarked, text):
        assert response.status_code == 403 and response.get_json()["error"]["code"] == "kids.bad_request"


def test_check_refuses_what_is_not_a_site_and_an_unknown_device(api_client, conn):
    unknown = api_client.post("/kids/api/v1/check", json={"site": "games.example"}, headers=MARKED)
    assert unknown.status_code == 403 and unknown.get_json()["error"]["code"] == "kids.unknown_device"

    _device(conn, user_id=_person(conn))
    for site in ("192.168.1.1", "not a site", ""):
        refused = api_client.post("/kids/api/v1/check", json={"site": site}, headers=MARKED)
        assert refused.status_code == 400

    not_text = api_client.post("/kids/api/v1/check", json={"site": ["games.example"]}, headers=MARKED)
    assert not_text.status_code == 400


def test_check_is_limited_per_device(api_client, conn):
    import kids_page

    _device(conn, user_id=_person(conn))
    statuses = [
        api_client.post("/kids/api/v1/check", json={"site": "games.example"}, headers=MARKED).status_code
        for _ in range(kids_page.CHECKS_PER_MINUTE + 2)
    ]

    assert statuses[:kids_page.CHECKS_PER_MINUTE] == [200] * kids_page.CHECKS_PER_MINUTE
    assert statuses[kids_page.CHECKS_PER_MINUTE:] == [429, 429]
    limited = api_client.post("/kids/api/v1/check", json={"site": "x"}, headers=MARKED)
    assert limited.get_json()["error"]["code"] == "kids.check.too_many"


def test_a_refused_address_spends_the_budget_too(api_client, conn):
    import kids_page

    _device(conn, user_id=_person(conn))
    for _ in range(kids_page.CHECKS_PER_MINUTE):
        api_client.post("/kids/api/v1/check", json={"site": "not a site"}, headers=MARKED)

    assert api_client.post("/kids/api/v1/check", json={"site": "games.example"}, headers=MARKED).status_code == 429


def test_check_puts_the_site_to_the_dns_apps_lists_for_the_callers_address(api_client, conn, monkeypatch):
    _device(conn, user_id=_person(conn))
    app = FakeLists(conn, monkeypatch, {"adult.example": ADULT_LIST})
    response = api_client.post("/kids/api/v1/check", json={"site": "adult.example"}, headers=MARKED)
    answer = response.get_json()

    assert (answer["verdict"], answer["cause"]["name"], answer["ask"]) == ("blocked", "Adult", "can")
    assert app.asked == [("adult.example", IP)]

    app.down = True
    unknown = api_client.post("/kids/api/v1/check", json={"site": "fine.example"}, headers=MARKED).get_json()

    assert (unknown["verdict"], unknown["ask"]) == ("unknown", None)


def test_check_opens_no_socket(api_client, conn, monkeypatch):
    import socket

    _device(conn, user_id=_person(conn))

    def _refuse(*args, **kwargs):
        raise AssertionError("a typed address must never be resolved or fetched")

    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)

    response = api_client.post("/kids/api/v1/check", json={"site": "https://games.example/x"}, headers=MARKED)
    assert response.status_code == 200


# ---- asking a parent ----

# ---- the link a block page gives (internal #210) ----

@pytest.mark.parametrize("site, url", [
    (None, "https://optigate.home/kids#check"),
    ("Games.Example.com", "https://optigate.home/kids#check=games.example.com"),
    ("https://games.example.com/play?x=1", "https://optigate.home/kids#check=games.example.com"),
    ("192.168.1.200", "https://optigate.home/kids#check"),
    ("not a site", "https://optigate.home/kids#check"),
    ("a\"><b>.example.com", "https://optigate.home/kids#check"),
])
def test_the_link_opens_the_check_screen_and_names_only_a_real_site(conn, site, url):
    _device(conn)

    assert KidsDashboardLink.for_client(conn, IP, site).url == url


def test_there_is_no_link_for_a_device_the_household_does_not_know(conn):
    assert KidsDashboardLink.for_client(conn, IP, "games.example.com") is None
    assert KidsDashboardLink.for_client(conn, None) is None


def test_the_dashboards_access_log_reads_all_use_an_index(alex, conn):
    """internal #463: every 60 s per device, so none of them reads the whole table."""
    _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"], source="Games")
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        _kid_requests(conn).to_json()
    finally:
        conn.set_trace_callback(None)

    reads = [s for s in statements if "FROM access_log" in s]
    assert reads
    for statement in reads:
        plan = " | ".join(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN " + statement))
        assert "SCAN access_log" not in plan, statement


def test_the_link_uses_the_households_own_host_name(conn):
    _device(conn)
    db.set_setting(conn, "optigate_hostname_prefix", "home")
    conn.commit()

    assert KidsDashboardLink.for_client(conn, IP).url.endswith("/kids#check")
    assert KidsDashboardLink.for_client(conn, IP).url == f"https://{db.optigate_hostname(conn)}/kids#check"


def _denied(conn, device_id, domain, reason="dns_category_deny", *, user_id=None, minutes_ago=5, series=None,
            source=None):
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row_id = conn.execute(
        "INSERT INTO access_log (ts, user_id, device_id, username, domain, path, series_id, series_name, allowed, "
        "reason, ip_address, block_source) VALUES (?, ?, ?, 'kid1', ?, NULL, ?, ?, 0, ?, ?, ?)",
        (stamp, user_id, device_id, domain, series[0] if series else None, series[1] if series else None,
         reason, IP, source),
    ).lastrowid
    conn.commit()
    return row_id


def _kid_requests(conn):
    return KidRequests(conn, KidDevice.at(conn, IP), IP)


@pytest.fixture
def alex(conn):
    """Alex's tablet, with Games blocked for Alex."""
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    _category(conn, "Games", r"games\.example", user_id=user_id)
    return {"user_id": user_id, "device_id": device_id}


def test_recently_blocked_lists_this_devices_own_blocks_once_each_newest_first(alex, conn):
    _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"], minutes_ago=30, source="Games")
    newest = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"], source="Games")
    show = _denied(conn, alex["device_id"], "www.crunchyroll.com", "show_not_approved", user_id=alex["user_id"],
                   minutes_ago=10, series=("GABC", "Frieren"))
    recent = _kid_requests(conn).to_json()["recent"]

    assert recent == [
        {"id": newest, "site": "games.example", "show": None, "cause": {"kind": "category", "name": "Games"},
         "ask": "can"},
        {"id": show, "site": "www.crunchyroll.com", "show": "Frieren", "cause": {"kind": "show", "name": "Frieren"},
         "ask": "can"},
    ]


def test_a_show_nobody_has_approved_gets_its_title_looked_up_and_kept(alex, conn, monkeypatch):
    """internal #143: the proxy only knows the title of a show somebody has
    approved, so a refused show arrives with an id and no name."""
    asked = []
    monkeypatch.setattr(report.cr_api, "series_title", lambda series_id: asked.append(series_id) or "Frieren")
    show = _denied(conn, alex["device_id"], "www.crunchyroll.com", "show_not_approved", user_id=alex["user_id"],
                   series=("GABC", None))

    for _ in range(2):
        assert _kid_requests(conn).to_json()["recent"] == [
            {"id": show, "site": "www.crunchyroll.com", "show": "Frieren", "cause": {"kind": "show", "name": "Frieren"},
             "ask": "can"},
        ]

    assert asked == ["GABC"]

    _kid_requests(conn).ask_for_recent(show)
    assert _kid_requests(conn).to_json()["requests"][0]["show"] == "Frieren"


def test_a_show_whose_title_cannot_be_found_is_still_listed(alex, conn, monkeypatch):
    monkeypatch.setattr(report.cr_api, "series_title", lambda series_id: None)
    show = _denied(conn, alex["device_id"], "www.crunchyroll.com", "show_not_approved", user_id=alex["user_id"],
                   series=("GABC", None))

    assert _kid_requests(conn).to_json()["recent"] == [
        {"id": show, "site": "www.crunchyroll.com", "show": None, "cause": {"kind": "show", "name": ""}, "ask": "can"},
    ]


def test_recently_blocked_leaves_out_what_is_old_someone_elses_or_not_the_households_to_allow(alex, conn):
    sam = _person(conn, "Sam", "kid2")
    sams = _device(conn, user_id=sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    _denied(conn, sams, "games.example", user_id=sam)
    _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"], minutes_ago=60 * 25)
    _denied(conn, alex["device_id"], "ads.example", "dns_native_filter_deny", user_id=alex["user_id"])
    _denied(conn, alex["device_id"], "odd.example", "address_mismatch", user_id=alex["user_id"])

    assert _kid_requests(conn).to_json()["recent"] == []


def test_recently_blocked_drops_what_is_no_longer_blocked(alex, conn):
    _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    _denied(conn, alex["device_id"], "www.crunchyroll.com", "show_not_approved", user_id=alex["user_id"],
            series=("GABC", "Frieren"))
    conn.execute("DELETE FROM category_users")
    conn.execute("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GABC', 'Frieren')",
                 (alex["user_id"],))
    conn.commit()

    assert _kid_requests(conn).to_json()["recent"] == []


def test_a_schedule_block_is_listed_with_its_reason_and_cannot_be_asked_around(conn):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    always = _schedule(conn, "House rules", [(EVERY_DAY, "00:00", "00:00")], user_id=user_id)
    _gate(conn, always, _category(conn, "Video", r"video\.example"))
    row = _denied(conn, device_id, "video.example", user_id=user_id)
    recent = _kid_requests(conn).to_json()["recent"]

    assert recent[0]["cause"] == {"kind": "schedule", "name": "House rules"} and recent[0]["ask"] is None
    with pytest.raises(ServiceError) as refusal:
        _kid_requests(conn).ask_for_recent(row)
    assert refusal.value.code == "kids.ask.not_found"


def test_asking_for_a_recent_block_marks_that_row_for_the_report(alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])

    assert _kid_requests(conn).ask_for_recent(row) == {"site": "games.example", "ask": "waiting"}
    pending = report.pending_requests(conn)
    assert [r["id"] for r in pending] == [row] and not pending[0]["asked_from_kids"]

    answer = _kid_requests(conn).to_json()
    assert answer["recent"][0]["ask"] == "waiting"
    assert [(r["site"], r["state"]) for r in answer["requests"]] == [("games.example", "waiting")]


def test_asking_twice_keeps_one_request(alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    _kid_requests(conn).ask_for_recent(row)
    first = conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (row,)).fetchone()[0]

    assert _kid_requests(conn).ask_for_recent(row) == {"site": "games.example", "ask": "waiting"}
    assert _kid_requests(conn).ask_for_site("games.example") == {"site": "games.example", "ask": "waiting"}
    assert len(report.pending_requests(conn)) == 1
    assert conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (row,)).fetchone()[0] == first


def test_a_row_of_another_device_cannot_be_asked_for(alex, conn):
    sam = _person(conn, "Sam", "kid2")
    sams = _device(conn, user_id=sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    conn.execute("INSERT INTO category_users (category_id, user_id) SELECT id, ? FROM categories", (sam,))
    theirs = _denied(conn, sams, "games.example", user_id=sam)

    for log_id in (theirs, 99999):
        with pytest.raises(ServiceError) as refusal:
            _kid_requests(conn).ask_for_recent(log_id)
        assert refusal.value.code == "kids.ask.not_found" and refusal.value.status == 404

    assert report.pending_requests(conn) == []


def test_asking_for_a_typed_site_writes_a_row_the_report_can_approve(alex, conn):
    assert _kid_requests(conn).ask_for_site("https://play.games.example/x") == {
        "site": "play.games.example", "ask": "waiting"}
    row = report.pending_requests(conn)[0]

    assert (row["domain"], row["reason"], row["block_source"]) == ("play.games.example", "dns_category_deny", "Games")
    assert (row["user_id"], row["device_id"], row["ip_address"]) == (alex["user_id"], alex["device_id"], IP)
    assert row["asked_from_kids"] == 1 and row["allowed"] == 0 and row["path"] is None
    shown = report.row_json(row, {}, report.BlockSources(conn))
    assert shown["asked_from_kids"] is True and shown["approvable"] is True
    assert shown["blocked_by"] == {"kind": "category", "name": "Games"}
    # Asked about, never visited: it is not one of the device's own blocks.
    assert _kid_requests(conn).to_json()["recent"] == []


def test_asking_for_a_typed_site_uses_the_devices_own_recent_block_when_there_is_one(alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    _kid_requests(conn).ask_for_site("games.example")

    assert [r["id"] for r in report.pending_requests(conn)] == [row]
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 1


def test_a_managed_domain_can_be_asked_for_and_approved_from_the_report(conn):
    user_id = _person(conn)
    _device(conn, user_id=user_id)
    conn.execute(
        "INSERT INTO domains (pattern, mode, created_at) VALUES ('private\\.example', 'splice', ?)", (db.now_iso(),),
    )
    conn.commit()
    _kid_requests(conn).ask_for_site("private.example")
    row = report.pending_requests(conn)[0]
    assert row["reason"] == "domain_not_assigned"

    report.approve(conn, row["id"], "user")
    assert _checked(conn, "private.example", datetime.now(timezone.utc))["verdict"] == "allowed"
    assert [(r["site"], r["state"]) for r in _kid_requests(conn).to_json()["requests"]] == [
        ("private.example", "approved")]


@pytest.mark.parametrize("site", ["unlisted.example", "youtube.com"])
def test_what_is_not_blocked_cannot_be_asked_for(alex, conn, site):
    with pytest.raises(ServiceError) as refusal:
        _kid_requests(conn).ask_for_site(site)

    assert refusal.value.code == "kids.ask.cannot"
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_a_schedule_a_pause_and_a_lockout_cannot_be_asked_around(conn):
    user_id = _person(conn)
    device_id = _device(conn, user_id=user_id)
    always = _schedule(conn, "House rules", [(EVERY_DAY, "00:00", "00:00")], user_id=user_id)
    _gate(conn, always, _category(conn, "Video", r"video\.example"))

    with pytest.raises(ServiceError):
        _kid_requests(conn).ask_for_site("video.example")

    conn.execute("UPDATE devices SET quarantined_at = ? WHERE id = ?", (db.now_iso(), device_id))
    with pytest.raises(ServiceError):
        _kid_requests(conn).ask_for_site("video.example")

    assert report.pending_requests(conn) == []


def test_what_is_not_a_site_cannot_be_asked_for(alex, conn):
    with pytest.raises(ServiceError) as refusal:
        _kid_requests(conn).ask_for_site("192.168.1.1")

    assert refusal.value.code == "kids.check.not_a_site"


def test_a_dismissed_request_shows_as_declined_and_cannot_be_asked_again_for_a_week(alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    _kid_requests(conn).ask_for_recent(row)
    report.dismiss_request(conn, row)
    answer = _kid_requests(conn).to_json()

    assert [(r["state"], r["answered_at"] is not None) for r in answer["requests"]] == [("declined", True)]
    assert answer["recent"][0]["ask"] == "declined"
    for ask in (lambda: _kid_requests(conn).ask_for_recent(row), lambda: _kid_requests(conn).ask_for_site("games.example")):
        with pytest.raises(ServiceError) as refusal:
            ask()
        assert refusal.value.code == "kids.ask.declined"
    assert report.pending_requests(conn) == []

    conn.execute("UPDATE access_log SET approval_answered_at = '2026-01-01T00:00:00Z'")
    conn.commit()
    assert _kid_requests(conn).ask_for_recent(row)["ask"] == "waiting"


def test_dismissing_a_row_nobody_asked_about_records_no_answer(alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    report.dismiss_request(conn, row)

    assert conn.execute("SELECT approval_answer FROM access_log WHERE id = ?", (row,)).fetchone()[0] is None
    assert _kid_requests(conn).to_json()["requests"] == []


def test_a_request_the_report_refuses_is_not_shown_as_approved(alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    _kid_requests(conn).ask_for_recent(row)

    with pytest.raises(ServiceError, match="Unknown approval scope"):
        report.approve(conn, row, "group")

    answered = conn.execute("SELECT approval_answer FROM access_log WHERE id = ?", (row,)).fetchone()[0]
    assert answered is None


def test_at_most_ten_requests_wait_at_once(alex, conn):
    for n in range(KidRequests.MAX_WAITING):
        _kid_requests(conn).ask_for_site(f"g{n}.games.example")

    with pytest.raises(ServiceError) as refusal:
        _kid_requests(conn).ask_for_site("one-more.games.example")

    assert refusal.value.code == "kids.ask.limit" and refusal.value.params == {"count": 10}
    assert len(report.pending_requests(conn)) == KidRequests.MAX_WAITING


def test_requests_are_the_persons_own_across_their_devices_and_nobody_elses(alex, conn):
    second = _device(conn, user_id=alex["user_id"], label="Laptop", mac="aa:bb:cc:dd:ee:22", ip="192.168.1.201")
    sam = _person(conn, "Sam", "kid2")
    sams = _device(conn, user_id=sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    for device_id, user_id, site in ((second, alex["user_id"], "laptop.games.example"),
                                     (sams, sam, "sams.games.example")):
        row = _denied(conn, device_id, site, user_id=user_id)
        conn.execute("UPDATE access_log SET approval_requested_at = ? WHERE id = ?", (db.now_iso(), row))
    conn.commit()

    assert [r["site"] for r in _kid_requests(conn).to_json()["requests"]] == ["laptop.games.example"]


def test_youtube_requests_are_counted_for_the_link_to_the_watch_page(alex, conn):
    conn.execute(
        "INSERT INTO yt_requests (user_id, device_id, kind, target_id, title, status, created_at) "
        "VALUES (?, ?, 'video', 'abc', 'A video', 'pending', ?)", (alex["user_id"], alex["device_id"], db.now_iso()),
    )
    conn.commit()

    assert _kid_requests(conn).to_json()["youtube_waiting"] == 1


# ---- the request endpoints ----

def test_the_check_answer_says_whether_the_site_can_be_asked_for(api_client, alex, conn):
    def ask_of(site):
        return api_client.post("/kids/api/v1/check", json={"site": site}, headers=MARKED).get_json()["ask"]

    assert ask_of("games.example") == "can"
    assert ask_of("unlisted.example") is None

    created = api_client.post("/kids/api/v1/requests", json={"site": "games.example"}, headers=MARKED)
    assert created.status_code == 201 and created.get_json() == {"site": "games.example", "ask": "waiting"}
    assert ask_of("games.example") == "waiting"


def test_the_requests_endpoints_answer_for_the_callers_own_device(api_client, alex, conn):
    row = _denied(conn, alex["device_id"], "games.example", user_id=alex["user_id"])
    listed = api_client.get("/kids/api/v1/requests")

    assert listed.status_code == 200 and listed.headers["Cache-Control"] == "no-store"
    assert [item["id"] for item in listed.get_json()["recent"]] == [row]

    asked = api_client.post("/kids/api/v1/requests", json={"log_id": row}, headers=MARKED)
    assert asked.status_code == 201
    assert api_client.get("/kids/api/v1/requests").get_json()["requests"][0]["state"] == "waiting"


def test_asking_needs_the_marked_json_request_and_a_known_device(api_client, conn):
    unknown = api_client.post("/kids/api/v1/requests", json={"site": "games.example"}, headers=MARKED)
    assert unknown.status_code == 403 and unknown.get_json()["error"]["code"] == "kids.unknown_device"
    assert api_client.get("/kids/api/v1/requests").status_code == 403

    _device(conn, user_id=_person(conn))
    form = api_client.post("/kids/api/v1/requests", data={"site": "games.example"})
    unmarked = api_client.post("/kids/api/v1/requests", json={"site": "games.example"})
    for response in (form, unmarked):
        assert response.status_code == 403 and response.get_json()["error"]["code"] == "kids.bad_request"

    for body in ({}, {"log_id": True}, {"log_id": "7"}, {"site": 7}):
        assert api_client.post("/kids/api/v1/requests", json=body, headers=MARKED).status_code == 400

    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_asking_grants_nothing(api_client, alex, conn):
    api_client.post("/kids/api/v1/requests", json={"site": "games.example"}, headers=MARKED)

    assert _checked(conn, "games.example", datetime.now(timezone.utc))["verdict"] == "blocked"
    for table in ("user_domains", "user_adguard_allowlist", "adguard_allowlist", "category_overrides"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


# ---- the schema change ----

def test_a_database_from_before_the_request_answers_gains_the_columns(conn):
    conn.execute(
        "INSERT INTO access_log (ts, username, domain, allowed, reason) VALUES (?, 'kid1', 'example.com', 0, 'x')",
        (db.now_iso(),),
    )
    conn.commit()
    new = ("asked_from_kids", "approval_answer", "approval_answered_at")
    old = [r["name"] for r in conn.execute("PRAGMA table_info(access_log)") if r["name"] not in new]
    conn.execute(f"CREATE TABLE access_log_before AS SELECT {', '.join(old)} FROM access_log")
    conn.execute("DROP TABLE access_log")
    conn.execute("ALTER TABLE access_log_before RENAME TO access_log")
    conn.commit()

    db._migrate(conn)
    db._migrate(conn)

    row = conn.execute("SELECT * FROM access_log WHERE domain = 'example.com'").fetchone()
    assert (row["username"], row["asked_from_kids"], row["approval_answer"], row["approval_answered_at"]) == (
        "kid1", 0, None, None)
    columns = [r["name"] for r in conn.execute("PRAGMA table_info(access_log)")]
    assert columns.count("asked_from_kids") == 1


class TestTilesWhileTheInternetIsOff:
    """A paused or locked-out device can open the Kids Dashboard (internal #174
    step 5). Its services are still its own, and lead nowhere."""

    def _tiles_of(self, conn):
        return KidHome(conn, IP, FRIDAY_1PM).to_json()["tiles"]

    def test_a_paused_person_keeps_their_tiles_marked_off(self, conn):
        user_id = _person(conn)
        _device(conn, user_id=user_id)
        _youtube_on(conn, user_id)
        conn.execute("UPDATE users SET paused_at = ?", (db.now_iso(),))

        tiles = self._tiles_of(conn)

        assert [tile["key"] for tile in tiles] == ["youtube"]
        assert tiles[0]["blocked"] == {"kind": "off", "name": ""}

    def test_a_lockout_marks_every_tile_off(self, conn):
        user_id = _person(conn)
        _device(conn, user_id=user_id)
        _youtube_on(conn, user_id)
        _schedule(conn, "Bedtime", [(EVERY_DAY, "00:00", "00:00")], user_id=user_id, lockout=1)

        assert [tile["blocked"] for tile in self._tiles_of(conn)] == [{"kind": "off", "name": ""}]

    def test_a_device_that_is_never_filtered_still_has_no_tiles(self, conn):
        user_id = _person(conn)
        _device(conn, user_id=user_id, ignored=1)
        _youtube_on(conn, user_id)

        assert self._tiles_of(conn) == []


class TestInstallManifest:
    """What a browser fetches to install the Kids Dashboard (internal #174 step 6)."""

    def test_it_is_a_manifest_for_the_kids_origin(self, api_client):
        import kids_page

        response = api_client.get("/kids/manifest.webmanifest", headers={KidsFront.HEADER: KidsFront.KIDS})
        manifest = response.get_json(force=True)

        assert response.status_code == 200
        assert response.headers["Content-Type"] == "application/manifest+json"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert manifest["name"] == manifest["short_name"] == "OptiGate Kids"
        assert manifest["start_url"] == manifest["id"] == "/kids" and manifest["scope"] == "/"
        assert manifest["display"] == "standalone"
        assert "manifest-src 'self'" in kids_page.KIDS_CSP

    def test_its_icons_exist_at_the_sizes_it_names_and_pass_the_kids_front(self, api_app, api_client):
        import struct
        from pathlib import Path

        import kids_page

        for icon in kids_page.InstallManifest().to_json()["icons"]:
            assert KidsFront().allows(icon["src"])
            png = (Path(api_app.static_folder) / icon["src"].removeprefix("/static/")).read_bytes()
            width, height = struct.unpack(">II", png[16:24])

            assert png[:8] == b"\x89PNG\r\n\x1a\n" and f"{width}x{height}" == icon["sizes"]

    def test_everything_it_points_to_stays_on_the_kids_origin(self):
        import kids_page

        manifest = kids_page.InstallManifest().to_json()
        addresses = [manifest["start_url"], manifest["scope"], manifest["id"]] + [i["src"] for i in manifest["icons"]]

        assert all(address.startswith("/") and "//" not in address for address in addresses)

    def test_the_page_registers_only_the_push_only_worker(self):
        """internal #265: one worker, for alerts, which can never answer a request
        (tests/test_kids_alerts.py checks the worker itself)."""
        import re
        from pathlib import Path

        kids_source = Path(__file__).resolve().parent.parent / "spa" / "src" / "kids"
        sources = {path.name: path.read_text(encoding="utf-8") for path in kids_source.rglob("*.ts*")
                   if ".test." not in path.name}
        registering = {name for name, source in sources.items() if ".register(" in source}

        assert registering == {"devicePush.ts"}
        assert re.findall(r"\.register\(([^,)]+)", sources["devicePush.ts"]) == ["PUSH_WORKER"]
        assert "export const PUSH_WORKER = '/kids/push-worker.js';" in sources["devicePush.ts"]


class TestRecentlyBlockedIsWhatAPersonOpened:
    """Apps look up API, logging and asset hosts in the background. They
    are blocked like anything else and are not listed (owner, 2026-10-10)."""

    @pytest.mark.parametrize("host,listed", [
        ("roblox.com", True),
        ("www.roblox.com", True),
        ("m.roblox.com", True),
        ("WWW.Roblox.com", True),
        ("bbc.co.uk", True),
        ("www.bbc.co.uk", True),
        ("apis.roblox.com", False),
        ("geller-pa.googleapis.com", False),
        ("static.rbxcdn.com", False),
        ("news.bbc.co.uk", False),
        ("a.b.example.com", False),
        ("www.cdn.example.com", False),
    ])
    def test_a_sites_own_name_or_its_www_form_is_a_front_door(self, host, listed):
        assert kid_home.FrontDoor(host).is_one() is listed

    def test_background_hosts_of_a_blocked_site_are_left_out(self, alex, conn):
        _category(conn, "Roblox", r"(.*\.)?roblox\.example", user_id=alex["user_id"])
        site = _denied(conn, alex["device_id"], "www.roblox.example", user_id=alex["user_id"], minutes_ago=9)
        for host in ("apis.roblox.example", "users.roblox.example", "ephemeralcounters.api.roblox.example"):
            _denied(conn, alex["device_id"], host, user_id=alex["user_id"])

        assert [item["id"] for item in _kid_requests(conn).to_json()["recent"]] == [site]

    def test_a_show_the_proxy_refused_is_listed_whatever_its_host(self, alex, conn):
        show = _denied(conn, alex["device_id"], "beta.crunchyroll.com", "show_not_approved",
                       user_id=alex["user_id"], series=("GABC", "Frieren"))

        assert [item["id"] for item in _kid_requests(conn).to_json()["recent"]] == [show]

    def test_a_background_host_can_still_be_checked_and_asked_for_by_typing_it(self, alex, conn):
        _category(conn, "Roblox", r"(.*\.)?roblox\.example", user_id=alex["user_id"])

        answer = SiteCheck(conn, KidDevice.at(conn, IP)).check("apis.roblox.example")

        assert answer["verdict"] == "blocked"
        assert _kid_requests(conn).ask_for_site("apis.roblox.example")["ask"] == "waiting"
