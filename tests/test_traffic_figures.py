"""The Report's traffic figures (internal #145): dashboard/services/traffic_figures.py."""
from __future__ import annotations

import zoneinfo
from datetime import datetime

import pytest

import db
import traffic_counts
from services import filters, report, traffic_figures
from services.time_range import TimeRange
from services.traffic_figures import TrafficFigures
from traffic_counts import ALLOWED, OWN_RULE, SYSTEM, UNWANTED

NEW_YORK = zoneinfo.ZoneInfo("America/New_York")
# Saturday noon in New York, 16:00 UTC.
NOW = datetime(2026, 10, 10, 12, 0, tzinfo=NEW_YORK)
TODAY = "2026-10-10"
YESTERDAY = "2026-10-09"


def _count(conn, hour, kind, count, *, device_id=0, name=""):
    conn.execute(
        "INSERT INTO traffic_counts (hour, device_id, kind, name, count) VALUES (?,?,?,?,?)",
        (hour, device_id, kind, name, count),
    )
    conn.commit()


def _log(conn, domain, reason, ts, *, username="kid1", device_id=None, allowed=0):
    conn.execute(
        "INSERT INTO access_log (ts, username, device_id, domain, allowed, reason) VALUES (?,?,?,?,?,?)",
        (ts, username, device_id, domain, allowed, reason),
    )
    conn.commit()


def _figures(conn, *, period="7d", target=None, now=NOW, **filters_kw) -> dict:
    args = {"range": period} if isinstance(period, str) else period
    f = report.ReportFilters(target=target, status=filters_kw.get("status", ""),
                             period=TimeRange.from_args(args, NEW_YORK, now),
                             show_routine=filters_kw.get("show_routine", False),
                             show_native_blocks=filters_kw.get("show_native_blocks", False))
    return TrafficFigures(conn, f).to_json()


def _day(figures, date) -> dict:
    """The bar of a local day."""
    return next(
        b for b in figures["bars"]
        if datetime.fromisoformat(b["start"].replace("Z", "+00:00")).astimezone(NEW_YORK).date().isoformat() == date
    )


@pytest.fixture
def people(conn):
    """Alex's phone, and a TV in a group."""
    now = db.now_iso()
    alex = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid1','Alex','x',?)", (now,)
    ).lastrowid
    group = conn.execute("INSERT INTO groups (name, created_at) VALUES ('TVs', ?)", (now,)).lastrowid
    phone = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, created_at) VALUES ('aa:bb:cc:dd:ee:11','Phone',?,?)",
        (alex, now),
    ).lastrowid
    tv = conn.execute(
        "INSERT INTO devices (mac_address, label, group_id, created_at) VALUES ('aa:bb:cc:dd:ee:10','TV',?,?)",
        (group, now),
    ).lastrowid
    conn.commit()
    return {"alex": alex, "group": group, "phone": phone, "tv": tv}


def _target(conn, kind, table, row_id):
    return filters.TargetFilter(kind, conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone())


# ---- before anything is counted ----

def test_nothing_is_shown_before_the_first_count(conn):
    _log(conn, "shows.example", "show_not_approved", "2026-10-10T15:00:00Z")

    figures = _figures(conn)

    assert figures["counted_from"] is None
    assert figures["unwanted"] == {"count": 0, "regular": 0, "pct": None}
    assert figures["own_rules"] == {"count": 0}
    assert figures["by_rule"] == [] and figures["top_unwanted"] == []
    assert len(figures["bars"]) == 8 and len(figures["hours"]) == 24


# ---- unwanted traffic ----

def test_unwanted_is_a_share_of_the_traffic_the_households_rules_did_not_block(conn):
    _count(conn, "2026-10-10T15", ALLOWED, 880)
    _count(conn, "2026-10-10T15", UNWANTED, 120, name="AdGuard DNS filter")
    _count(conn, "2026-10-10T15", OWN_RULE, 500, name="Games")
    _count(conn, "2026-10-10T15", SYSTEM, 300)

    assert _figures(conn)["unwanted"] == {"count": 120, "regular": 1000, "pct": 12.0}


def test_the_share_keeps_one_decimal(conn):
    _count(conn, "2026-10-10T15", ALLOWED, 2997)
    _count(conn, "2026-10-10T15", UNWANTED, 3)

    assert _figures(conn)["unwanted"]["pct"] == 0.1


def test_each_day_is_a_local_day(conn):
    # 03:00 UTC on the 10th is 11 PM on the 9th in New York.
    _count(conn, "2026-10-10T03", UNWANTED, 5)
    _count(conn, "2026-10-10T04", UNWANTED, 7)

    figures = _figures(conn)

    assert _day(figures, YESTERDAY)["unwanted"] == 5
    assert _day(figures, TODAY)["unwanted"] == 7


def test_counts_from_before_the_period_are_left_out(conn):
    _count(conn, "2026-10-01T15", UNWANTED, 50)
    _count(conn, "2026-10-10T15", UNWANTED, 2)

    assert _figures(conn, period="7d")["unwanted"]["count"] == 2
    assert _figures(conn, period="14d")["unwanted"]["count"] == 52


# ---- the period, by the hour (internal #254) ----

def test_last_24_hours_is_the_hours_before_now_not_today(conn):
    # NOW is noon in New York, 16:00 UTC: the 24 hours start at 16:00 UTC on the 9th.
    _count(conn, "2026-10-09T15", UNWANTED, 1)
    _count(conn, "2026-10-09T16", UNWANTED, 10)
    _count(conn, "2026-10-10T03", UNWANTED, 100)

    figures = _figures(conn, period="24h")

    assert figures["unwanted"]["count"] == 110
    assert figures["unit"] == "hour"
    assert figures["from"] == "2026-10-09T16:00:00Z"
    assert sum(b["unwanted"] for b in figures["bars"]) == 110


def test_last_hour_is_counted_by_the_whole_hours_it_touches(conn):
    _count(conn, "2026-10-10T14", UNWANTED, 1)
    _count(conn, "2026-10-10T15", UNWANTED, 10)
    _count(conn, "2026-10-10T16", UNWANTED, 100)

    # 12:20 PM in New York: the hour runs from 15:20 UTC.
    figures = _figures(conn, period="1h", now=datetime(2026, 10, 10, 12, 20, tzinfo=NEW_YORK))

    assert figures["from"] == "2026-10-10T15:00:00Z"
    assert figures["unit"] == "hour"
    assert [b["unwanted"] for b in figures["bars"]] == [10, 100]
    assert [b["partial"] for b in figures["bars"]] == [False, True]
    assert figures["bars"][-1]["end"] == "2026-10-10T16:20:00Z"


def test_a_custom_range_counts_only_the_hours_it_touches(conn):
    # 09:15 to 10:45 in New York is 13:15 to 14:45 UTC.
    _count(conn, "2026-10-09T12", UNWANTED, 1)
    _count(conn, "2026-10-09T13", UNWANTED, 10)
    _count(conn, "2026-10-09T14", UNWANTED, 100)
    _count(conn, "2026-10-09T15", UNWANTED, 1000)
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-09T14:59:00Z")
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-09T15:00:00Z")
    _log(conn, "ads.example", "dns_native_filter_deny", "2026-10-09T13:05:00Z")
    _log(conn, "late-ads.example", "dns_native_filter_deny", "2026-10-09T15:05:00Z")

    figures = _figures(conn, period={"range": "custom", "from": "2026-10-09T09:15", "to": "2026-10-09T10:45"})

    assert figures["unwanted"]["count"] == 110
    assert figures["own_rules"] == {"count": 1}
    assert figures["top_unwanted"] == [{"domain": "ads.example", "count": 1}]
    assert figures["from"] == "2026-10-09T13:00:00Z"
    assert [(b["start"], b["end"]) for b in figures["bars"]] == [
        ("2026-10-09T13:00:00Z", "2026-10-09T14:00:00Z"), ("2026-10-09T14:00:00Z", "2026-10-09T15:00:00Z")]


# ---- blocked by the household's own rules ----

def test_own_rules_add_dns_blocks_and_proxy_blocks(conn):
    _count(conn, "2026-10-09T14", ALLOWED, 1)
    _count(conn, "2026-10-10T15", OWN_RULE, 40, name="Games")
    _count(conn, "2026-10-10T15", OWN_RULE, 6)
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-10T15:10:00Z")
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-10T15:20:00Z")
    _log(conn, "comics.example", "path_not_allowed", "2026-10-10T15:30:00Z")
    _log(conn, "www.youtube.com", "yt_not_approved", "2026-10-10T03:30:00Z")

    figures = _figures(conn)

    assert figures["own_rules"] == {"count": 50}
    assert figures["by_rule"] == [
        {"rule": "category", "name": "Games", "count": 40},
        {"rule": "site", "name": None, "count": 7},
        {"rule": "crunchyroll", "name": None, "count": 2},
        {"rule": "youtube", "name": None, "count": 1},
    ]
    assert _day(figures, TODAY)["own_rules"] == 49 and _day(figures, YESTERDAY)["own_rules"] == 1


def test_what_the_system_refuses_whatever_the_rules_say_is_not_an_own_rule(conn):
    _count(conn, "2026-10-10T14", ALLOWED, 1)
    for reason in ("outside_lan", "blocked_shape", "resolution_failed", "yt_blocked_shape", "address_mismatch"):
        _log(conn, "x.example", reason, "2026-10-10T15:00:00Z")

    assert _figures(conn)["own_rules"] == {"count": 0}


def test_dns_blocks_in_the_report_log_are_not_counted_a_second_time(conn):
    _count(conn, "2026-10-10T15", OWN_RULE, 3, name="Games")
    for reason in ("dns_category_deny", "dns_hard_deny", "dns_tier_denied"):
        _log(conn, "play.games.example", reason, "2026-10-10T15:00:00Z")

    assert _figures(conn)["own_rules"] == {"count": 3}


def test_proxy_blocks_from_before_counting_started_are_left_out(conn):
    """Otherwise the days before would show the proxy's blocks alone."""
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-08T15:00:00Z")
    _count(conn, "2026-10-09T15", ALLOWED, 1)
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-09T16:00:00Z")

    figures = _figures(conn)

    assert figures["counted_from"] == "2026-10-09T15:00:00Z"
    assert figures["own_rules"] == {"count": 1}


def test_a_site_a_child_only_asked_about_is_not_a_block(conn):
    _count(conn, "2026-10-10T14", ALLOWED, 1)
    _log(conn, "games.example", "domain_not_assigned", "2026-10-10T15:00:00Z")
    conn.execute("UPDATE access_log SET asked_from_kids = 1")
    conn.commit()

    assert _figures(conn)["own_rules"] == {"count": 0}


# ---- who ----

def test_a_person_is_the_devices_that_are_theirs(conn, people):
    _count(conn, "2026-10-10T15", ALLOWED, 90, device_id=people["phone"])
    _count(conn, "2026-10-10T15", UNWANTED, 10, device_id=people["phone"])
    _count(conn, "2026-10-10T15", UNWANTED, 400, device_id=people["tv"])
    _count(conn, "2026-10-10T15", UNWANTED, 77)
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-10T15:10:00Z", username="kid1")
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-10T15:10:00Z", username="kid2")

    figures = _figures(conn, target=_target(conn, "user", "users", people["alex"]))

    assert figures["unwanted"] == {"count": 10, "regular": 100, "pct": 10.0}
    assert figures["own_rules"] == {"count": 1}


def test_a_group_and_a_device(conn, people):
    _count(conn, "2026-10-10T15", UNWANTED, 10, device_id=people["phone"])
    _count(conn, "2026-10-10T15", UNWANTED, 400, device_id=people["tv"])

    group = _figures(conn, target=_target(conn, "group", "groups", people["group"]))
    device = _figures(conn, target=_target(conn, "device", "devices", people["phone"]))

    assert group["unwanted"]["count"] == 400 and device["unwanted"]["count"] == 10


def test_the_result_filter_and_the_two_switches_change_nothing(conn):
    _count(conn, "2026-10-10T15", ALLOWED, 90)
    _count(conn, "2026-10-10T15", UNWANTED, 10)
    _log(conn, "ads.example", "dns_native_filter_deny", "2026-10-10T15:00:00Z")
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-10T15:10:00Z")

    plain = _figures(conn)

    assert _figures(conn, status="allowed") == plain
    assert _figures(conn, status="blocked", show_routine=True, show_native_blocks=True) == plain


# ---- top unwanted hosts, busiest hours ----

def test_top_unwanted_hosts_most_blocked_first(conn):
    _count(conn, "2026-10-10T14", ALLOWED, 1)
    for host, times in (("ads.example", 3), ("track.example", 1)):
        for minute in range(times):
            _log(conn, host, "dns_native_filter_deny", f"2026-10-10T15:{minute:02d}:00Z")
    _log(conn, "play.games.example", "dns_category_deny", "2026-10-10T15:00:00Z")

    assert _figures(conn)["top_unwanted"] == [
        {"domain": "ads.example", "count": 3}, {"domain": "track.example", "count": 1}]


def test_busiest_hours_are_local_hours_added_up_over_the_period(conn):
    # 15:00 UTC is 11 AM in New York.
    _count(conn, "2026-10-10T15", ALLOWED, 30)
    _count(conn, "2026-10-09T15", ALLOWED, 20)
    _count(conn, "2026-10-10T15", UNWANTED, 4)
    _count(conn, "2026-10-10T15", OWN_RULE, 3, name="Games")
    _count(conn, "2026-10-10T15", SYSTEM, 2)

    hours = _figures(conn)["hours"]

    assert hours[11] == {"hour": 11, "allowed": 50, "blocked": 9}
    assert sum(h["allowed"] + h["blocked"] for h in hours) == 59


def test_only_the_busiest_rules_are_listed(conn):
    for i in range(12):
        _count(conn, "2026-10-10T15", OWN_RULE, 100 - i, name=f"Category {i:02d}")

    by_rule = _figures(conn)["by_rule"]

    assert [r["name"] for r in by_rule] == [f"Category {i:02d}" for i in range(8)]
    assert traffic_counts.HOUR_LENGTH == 13


# ---- lookups and devices (internal #500) ----

def test_lookups_are_every_dns_lookup_by_outcome_without_the_proxys_blocks(conn):
    _count(conn, "2026-10-10T15", ALLOWED, 880)
    _count(conn, "2026-10-10T15", UNWANTED, 120, name="AdGuard DNS filter")
    _count(conn, "2026-10-10T15", OWN_RULE, 50, name="Games")
    _count(conn, "2026-10-10T15", SYSTEM, 300)
    _log(conn, "crunchyroll.com", "show_not_approved", "2026-10-10T15:10:00Z")

    figures = _figures(conn)

    assert figures["lookups"] == {"count": 1350, "allowed": 880, "unwanted": 120, "own_rules": 50, "system": 300}
    assert figures["own_rules"] == {"count": 51}
    today = _day(figures, TODAY)
    assert (today["lookups"], today["blocked"], today["own_rules"]) == (1350, 470, 51)


def test_busiest_devices_most_lookups_first_with_their_blocks(conn, people):
    _count(conn, "2026-10-10T15", ALLOWED, 90, device_id=people["phone"])
    _count(conn, "2026-10-10T15", OWN_RULE, 10, device_id=people["phone"], name="Games")
    _count(conn, "2026-10-10T15", ALLOWED, 300, device_id=people["tv"])
    _count(conn, "2026-10-10T15", SYSTEM, 5, device_id=people["tv"])
    _count(conn, "2026-10-10T15", ALLOWED, 40)

    assert _figures(conn)["devices"] == [
        {"device_id": people["tv"], "name": "TV", "lookups": 305, "blocked": 5},
        {"device_id": people["phone"], "name": "Phone", "lookups": 100, "blocked": 10},
        {"device_id": None, "name": None, "lookups": 40, "blocked": 0},
    ]


def test_busiest_devices_follow_the_person_and_the_period(conn, people):
    _count(conn, "2026-10-10T15", ALLOWED, 90, device_id=people["phone"])
    _count(conn, "2026-10-01T15", ALLOWED, 999, device_id=people["phone"])
    _count(conn, "2026-10-10T15", ALLOWED, 300, device_id=people["tv"])

    devices = _figures(conn, target=_target(conn, "user", "users", people["alex"]))["devices"]

    assert devices == [{"device_id": people["phone"], "name": "Phone", "lookups": 90, "blocked": 0}]


def test_only_the_busiest_devices_are_listed(conn):
    for i in range(traffic_figures.DEVICE_LIMIT + 2):
        device = conn.execute(
            "INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (f"aa:bb:cc:00:00:{i:02d}", db.now_iso()),
        ).lastrowid
        _count(conn, "2026-10-10T15", ALLOWED, 100 + i, device_id=device)

    devices = _figures(conn)["devices"]

    assert len(devices) == traffic_figures.DEVICE_LIMIT
    assert devices[0]["name"] == f"aa:bb:cc:00:00:{traffic_figures.DEVICE_LIMIT + 1:02d}"


def test_lookups_of_removed_devices_join_the_row_without_a_device(conn, people):
    _count(conn, "2026-10-10T15", ALLOWED, 40)
    _count(conn, "2026-10-10T15", ALLOWED, 7, device_id=900)
    _count(conn, "2026-10-10T15", UNWANTED, 3, device_id=901)
    _count(conn, "2026-10-10T15", ALLOWED, 5, device_id=people["tv"])

    assert _figures(conn)["devices"] == [
        {"device_id": None, "name": None, "lookups": 50, "blocked": 3},
        {"device_id": people["tv"], "name": "TV", "lookups": 5, "blocked": 0},
    ]
