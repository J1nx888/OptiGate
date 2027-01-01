"""The Report API (the internal planning notes section 4)."""
from __future__ import annotations

import zoneinfo
from datetime import datetime, timedelta, timezone

import pytest

import cr_api
import db
from api_factories import make_access_log_row, make_device, make_domain, make_group, make_user


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def _ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _report(signed_in, **params):
    resp = signed_in.get("/api/v1/report", query_string=params)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


WEEK = {"range": "7d"}


def _approve(signed_in, log_id, scope="user", **extra):
    return signed_in.post("/api/v1/report/approve", json={"log_id": log_id, "scope": scope, **extra})


def _pending(log_id) -> bool:
    return _q("SELECT approval_requested_at IS NOT NULL FROM access_log WHERE id = ?", (log_id,))[0][0] == 1


def _category(name, *patterns):
    category_id = _exec("INSERT INTO categories (name, is_global, created_at) VALUES (?, 1, ?)", (name, db.now_iso()))
    for pattern in patterns:
        _exec("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?,?,'manual',?)",
              (category_id, pattern, db.now_iso()))
    return category_id


def test_needs_a_session(api_client):
    assert api_client.get("/api/v1/report").status_code == 401


# ---- the view and its filters ----

@pytest.fixture
def household(signed_in):
    kid = make_user("kid1", "Alex")
    other = make_user("kid2", "Sam")
    group = make_group("TVs")
    tv = make_device("aa:bb:cc:dd:ee:10", label="Living room TV", group_id=group)
    phone = make_device("aa:bb:cc:dd:ee:11", label="Phone", user_id=kid)
    rows = {
        "kid_blocked": make_access_log_row("blocked.example", user_id=kid, device_id=phone),
        "kid_allowed": make_access_log_row("ok.example", user_id=kid, device_id=phone, allowed=1,
                                           reason="user_domain"),
        "other": make_access_log_row("blocked.example", username="kid2", user_id=other),
        "tv": make_access_log_row("tv.example", username="Living room TV", device_id=tv,
                                  reason="dns_category_deny"),
        "routine": make_access_log_row("routine.example", user_id=kid, allowed=1, reason="dns_tier_allowed"),
        "native": make_access_log_row("ads.example", user_id=kid, reason="dns_native_filter_deny"),
        "old": make_access_log_row("old.example", user_id=kid, ts=_ago(days=3)),
    }
    return {"kid": kid, "other": other, "group": group, "tv": tv, "phone": phone, "rows": rows}


def _domains(view):
    return sorted(r["domain"] for r in view["rows"])


def _bar_total(view) -> int:
    return sum(b["allowed"] + b["blocked"] for b in view["bars"])


def test_defaults_hide_routine_and_native_blocks(signed_in, household):
    view = _report(signed_in, **WEEK)
    period = view["filters"].pop("period")
    assert view["filters"] == {"target": None, "status": "", "show_routine": False,
                               "show_native_blocks": False, "is_default": False}
    assert period["range"] == "7d"
    assert period["presets"] == ["today", "1h", "24h", "3d", "7d", "14d", "30d"]
    assert period["unit"] == "day"
    assert period["error"] is None
    assert _domains(view) == ["blocked.example", "blocked.example", "ok.example", "old.example", "tv.example"]
    assert view["totals"] == {"total": 5, "allowed": 1, "blocked": 4, "blocked_pct": 80}
    assert view["bars"][0]["start"] == period["start"]
    assert view["bars"][-1]["end"] == period["end"]
    assert _bar_total(view) == 5
    assert view["retention"] is None
    assert view["row_total"] == 5
    assert view["resolver_error"] is None


def test_nothing_chosen_is_today(signed_in, household):
    view = _report(signed_in)
    assert view["filters"]["period"]["range"] == "today"
    assert view["filters"]["is_default"] is True
    assert _domains(view) == ["blocked.example", "blocked.example", "ok.example", "tv.example"]


def test_routine_and_native_toggles(signed_in, household):
    assert "routine.example" in _domains(_report(signed_in, show_routine="1"))
    assert "ads.example" in _domains(_report(signed_in, show_native_blocks="1"))
    assert _report(signed_in, show_routine="1")["filters"]["is_default"] is False


@pytest.mark.parametrize("params, expected", [
    ({**WEEK, "status": "blocked"}, ["blocked.example", "blocked.example", "old.example", "tv.example"]),
    ({**WEEK, "status": "allowed"}, ["ok.example"]),
    ({"range": "24h"}, ["blocked.example", "blocked.example", "ok.example", "tv.example"]),
    ({"days": "1"}, ["blocked.example", "blocked.example", "ok.example", "tv.example"]),
])
def test_status_and_period_narrow_everything(signed_in, household, params, expected):
    view = _report(signed_in, **params)
    assert _domains(view) == expected
    assert view["totals"]["total"] == len(expected)
    assert _bar_total(view) == len(expected)
    assert sum(site["times"] for site in view["top_sites"]) == len(expected)


def test_target_filters(signed_in, household):
    kid = _report(signed_in, target=f"user:{household['kid']}", **WEEK)
    assert _domains(kid) == ["blocked.example", "ok.example", "old.example"]
    assert kid["filters"]["target"] == {"kind": "user", "id": household["kid"], "label": "Alex",
                                        "target": f"user:{household['kid']}"}
    assert _domains(_report(signed_in, target=f"group:{household['group']}")) == ["tv.example"]
    assert _domains(_report(signed_in, target=f"device:{household['phone']}")) == ["blocked.example", "ok.example"]
    # The legacy ?user=<username> still works.
    assert _domains(_report(signed_in, user="kid2")) == ["blocked.example"]


def test_invalid_days_and_stale_target_fall_back(signed_in, household):
    view = _report(signed_in, days="5", target="user:999", status="bogus")
    assert view["filters"]["period"]["range"] == "7d"
    assert view["filters"]["target"] is None
    assert view["filters"]["status"] == ""
    assert view["totals"]["total"] == 5


def test_rows_carry_device_columns_and_approvability(signed_in, household):
    rows = {r["id"]: r for r in _report(signed_in)["rows"]}
    row = rows[household["rows"]["kid_blocked"]]
    assert row["device_label"] == "Phone" and row["device_mac"] == "aa:bb:cc:dd:ee:11"
    assert row["approvable"] is True and row["allowed"] is False
    assert rows[household["rows"]["kid_allowed"]]["approvable"] is False
    unapprovable = make_access_log_row("x.example", user_id=household["kid"], reason="outside_lan",
                                       ip_address="203.0.113.5")
    row = {r["id"]: r for r in _report(signed_in)["rows"]}[unapprovable]
    assert row["approvable"] is False and row["ip_address"] == "203.0.113.5" and row["device_id"] is None


# ---- what blocked it, by name (internal #144) ----

def _blocked_by(signed_in, log_id):
    resp = _report(signed_in, show_native_blocks="1", show_routine="1")
    return {r["id"]: r for r in resp["rows"]}[log_id]["blocked_by"]


def test_a_category_block_names_the_category_stored_on_the_row(signed_in):
    log_id = make_access_log_row("tv.example", reason="dns_category_deny")
    _exec("UPDATE access_log SET block_source = 'Streaming' WHERE id = ?", (log_id,))
    assert _blocked_by(signed_in, log_id) == {"kind": "category", "name": "Streaming"}


def test_a_household_dns_deny_names_the_category_that_lists_the_site(signed_in):
    _category("Social Media", r"tiktok\.com")
    log_id = make_access_log_row("www.tiktok.com", reason="dns_hard_deny")
    assert _blocked_by(signed_in, log_id) == {"kind": "category", "name": "Social Media"}


def test_a_household_dns_deny_of_a_site_on_the_domains_page_is_not_a_category_block(signed_in):
    _category("Streaming", r"shows\.example")
    make_domain(r"shows\.example", mode="bump")
    log_id = make_access_log_row("shows.example", reason="dns_tier_denied")
    assert _blocked_by(signed_in, log_id) is None


def test_a_household_dns_deny_no_category_lists_is_not_a_category_block(signed_in):
    log_id = make_access_log_row("gone.example", reason="dns_hard_deny")
    assert _blocked_by(signed_in, log_id) is None


def test_a_filter_list_block_names_the_list(signed_in):
    log_id = make_access_log_row("ads.example", reason="dns_native_filter_deny")
    _exec("UPDATE access_log SET block_source = 'AdGuard DNS filter' WHERE id = ?", (log_id,))
    assert _blocked_by(signed_in, log_id) == {"kind": "filter_list", "name": "AdGuard DNS filter"}


@pytest.mark.parametrize("reason, allowed", [
    ("user_domain", 1), ("dns_tier_allowed", 1), ("show_not_approved", 0), ("a_reason_added_later", 0),
])
def test_nothing_else_names_what_blocked_it(signed_in, reason, allowed):
    log_id = make_access_log_row("site.example", reason=reason, allowed=allowed)
    _exec("UPDATE access_log SET block_source = 'Leftover' WHERE id = ?", (log_id,))
    assert _blocked_by(signed_in, log_id) is None


@pytest.mark.parametrize("allowed", [1, 0])
def test_a_restricted_mode_row_carries_its_videos_verdict_and_offers_nothing_to_approve(signed_in, allowed):
    """internal #336: the proxy logs it beside the video's own row, with the same verdict."""
    log_id = make_access_log_row("restrictmoderate.youtube.com", reason="yt_restricted_mode", allowed=allowed,
                                 series_id="aqz-KE-bpKQ", series_name="Big Buck Bunny")
    row = {r["id"]: r for r in _report(signed_in)["rows"]}[log_id]
    assert (row["allowed"], row["approvable"]) == (bool(allowed), False)
    assert row["item"] == {"integration": "youtube", "kind": "video", "name": "YouTube"}


# ---- what the two switches are hiding (internal #144) ----

def test_hidden_counts_say_what_each_switch_would_add(signed_in, household):
    make_access_log_row("ads2.example", user_id=household["kid"], reason="dns_native_filter_deny")
    assert _report(signed_in)["hidden"] == {"routine": 1, "native_blocks": 2}


def test_a_filter_lists_custom_answer_is_routine(signed_in, household):
    make_access_log_row("nas.example", user_id=household["kid"], allowed=1, reason="dns_filter_rewrite")

    assert "nas.example" not in _domains(_report(signed_in))
    assert "nas.example" in _domains(_report(signed_in, show_routine="1"))
    assert _report(signed_in)["hidden"]["routine"] == 2


def test_a_switch_that_is_on_hides_nothing(signed_in, household):
    assert _report(signed_in, show_routine="1")["hidden"] == {"routine": 0, "native_blocks": 1}
    assert _report(signed_in, show_native_blocks="1")["hidden"] == {"routine": 1, "native_blocks": 0}


def test_hidden_counts_follow_the_other_filters(signed_in, household):
    assert _report(signed_in, status="blocked")["hidden"] == {"routine": 0, "native_blocks": 1}
    assert _report(signed_in, target=f"user:{household['other']}")["hidden"] == {"routine": 0, "native_blocks": 0}


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _set_zone(name: str) -> None:
    conn = db.get_conn()
    db.set_setting(conn, "household_time_zone", name)
    conn.close()


def test_day_bars_follow_the_local_day(signed_in):
    _set_zone("America/New_York")
    tz = zoneinfo.ZoneInfo("America/New_York")
    midnight = datetime.combine(datetime.now(tz).date(), datetime.min.time(), tzinfo=tz)
    # 23:30 yesterday in New York is already today (or later) in UTC.
    make_access_log_row("late.example", ts=_iso(midnight - timedelta(minutes=30)))
    bars = _report(signed_in, **WEEK)["bars"]
    assert bars[-1]["start"] == _iso(midnight)
    assert bars[-1]["blocked"] == 0
    yesterday = datetime.combine(midnight.date() - timedelta(days=1), datetime.min.time(), tzinfo=tz)
    assert bars[-2] == {"start": _iso(yesterday), "end": _iso(midnight), "partial": False,
                        "allowed": 0, "blocked": 1}


def test_last_24_hours_counts_the_24_hours_before_now_not_today(signed_in):
    """internal #254: "Last 1 day" was today since midnight in the chart while the
    table counted the last 24 hours."""
    _set_zone("America/New_York")
    make_access_log_row("recent.example", ts=_ago(hours=23, minutes=50))
    make_access_log_row("older.example", ts=_ago(hours=24, minutes=10))
    view = _report(signed_in, range="24h")
    period = view["filters"]["period"]
    assert _utc(period["end"]) - _utc(period["start"]) == timedelta(hours=24)
    assert period["unit"] == "hour"
    assert _domains(view) == ["recent.example"]
    assert view["totals"]["total"] == 1
    assert _bar_total(view) == 1
    assert view["bars"][0]["start"] == period["start"]


def test_last_hour_is_drawn_in_5_minute_bars(signed_in):
    make_access_log_row("now.example", ts=_ago(minutes=30))
    make_access_log_row("earlier.example", ts=_ago(minutes=70))
    view = _report(signed_in, range="1h")
    assert view["filters"]["period"]["unit"] == "5min"
    assert _domains(view) == ["now.example"]
    assert _bar_total(view) == 1
    assert 12 <= len(view["bars"]) <= 13


@pytest.mark.parametrize("preset", ["1h", "24h", "3d", "7d", "14d", "30d"])
def test_each_preset_s_chart_counts_exactly_what_its_table_and_totals_count(signed_in, preset):
    _set_zone("Asia/Kolkata")  # half-hour offset: bar edges are not on the UTC hour
    for age in (timedelta(minutes=10), timedelta(minutes=50), timedelta(hours=5), timedelta(hours=23, minutes=59),
                timedelta(days=2), timedelta(days=6, hours=23), timedelta(days=13), timedelta(days=29, hours=23),
                timedelta(days=40)):
        make_access_log_row(f"{age.days}-{age.seconds}.example", ts=_ago(seconds=age.total_seconds()),
                            allowed=1 if age.seconds % 2 else 0, reason="user_domain")
    view = _report(signed_in, range=preset)
    assert _bar_total(view) == view["totals"]["total"] == len(view["rows"])
    assert sum(b["allowed"] for b in view["bars"]) == view["totals"]["allowed"]


def test_a_custom_range_shows_only_that_time_in_the_household_zone(signed_in):
    _set_zone("America/New_York")
    tz = zoneinfo.ZoneInfo("America/New_York")
    day = datetime.now(tz).date() - timedelta(days=1)

    def at(hour, minute=0):
        return _iso(datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(hour=hour, minute=minute))

    for name, ts in (("before", at(8, 59)), ("first", at(9)), ("last", at(14, 59)), ("after", at(15))):
        make_access_log_row(f"{name}.example", ts=ts)
    view = _report(signed_in, range="custom", **{"from": f"{day}T09:00", "to": f"{day}T15:00"})
    period = view["filters"]["period"]
    assert (period["range"], period["from"], period["to"]) == ("custom", f"{day}T09:00", f"{day}T15:00")
    assert (period["start"], period["end"]) == (at(9), at(15))
    assert period["unit"] == "hour"
    assert _domains(view) == ["first.example", "last.example"]
    assert [b["blocked"] for b in view["bars"]] == [1, 0, 0, 0, 0, 1]
    assert view["filters"]["is_default"] is False


def test_a_refused_custom_range_says_why_and_shows_the_default(signed_in, household):
    view = _report(signed_in, range="custom", **{"from": "2026-10-09T15:00", "to": "2026-10-09T09:00"})
    period = view["filters"]["period"]
    assert period["range"] == "today"
    assert period["error"]["code"] == "time_range.order"
    assert view["totals"]["total"] == 4


def test_a_range_reaching_past_the_short_retention_says_so(signed_in):
    start = (datetime.now(timezone.utc) - timedelta(days=45)).strftime("%Y-%m-%dT%H:%M")
    end = (datetime.now(timezone.utc) - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M")
    retention = _report(signed_in, range="custom", **{"from": start, "to": end})["retention"]
    assert retention["short_days"] == 30
    assert _utc(retention["short_from"]) > _utc(f"{start}:00Z")
    assert retention["kept_from"] is None


def test_a_range_older_than_anything_kept_says_so(signed_in):
    start = (datetime.now(timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M")
    end = (datetime.now(timezone.utc) - timedelta(days=380)).strftime("%Y-%m-%dT%H:%M")
    retention = _report(signed_in, range="custom", **{"from": start, "to": end})["retention"]
    assert retention["kept_days"] == 365
    assert retention["kept_from"] is not None


@pytest.mark.parametrize("preset", ["today", "1h", "24h", "7d", "30d"])
def test_no_preset_reaches_past_what_is_kept(signed_in, preset):
    assert _report(signed_in, range=preset)["retention"] is None


def test_old_days_addresses_still_open_the_right_window(signed_in):
    for days, preset in (("1", "24h"), ("7", "7d"), ("14", "14d"), ("30", "30d")):
        assert _report(signed_in, days=days)["filters"]["period"]["range"] == preset


def _waiting(signed_in) -> list[dict]:
    return signed_in.get("/api/v1/home").get_json()["site_requests"]


def test_requests_are_on_home_newest_request_first(signed_in, household):
    first = make_access_log_row("a.example", user_id=household["kid"], device_id=household["phone"],
                                approval_requested_at=_ago(minutes=5), ts=_ago(days=20))
    second = make_access_log_row("b.example", username="kid2", user_id=household["other"],
                                 approval_requested_at=_ago(minutes=1))
    waiting = _waiting(signed_in)
    assert [r["id"] for r in waiting] == [second, first]
    assert (waiting[1]["person"], waiting[1]["device_label"]) == ("Alex", "Phone")
    assert "pending" not in _report(signed_in)


def test_requests_are_capped_newest_kept_gh463(signed_in, household):
    from services.report import PENDING_ROW_LIMIT

    for n in range(PENDING_ROW_LIMIT + 1):
        newest = make_access_log_row(f"s{n}.example", user_id=household["kid"],
                                     approval_requested_at=_ago(minutes=PENDING_ROW_LIMIT + 1 - n))

    pending = _waiting(signed_in)

    assert len(pending) == PENDING_ROW_LIMIT
    assert pending[0]["id"] == newest


def test_resolver_error_is_shown(signed_in):
    conn = db.get_conn()
    db.set_setting(conn, "cr_resolver_last_error", "HTTP 401")
    conn.close()
    assert _report(signed_in)["resolver_error"] == "HTTP 401"


def test_routine_rows_still_obey_the_status_filter(signed_in, household):
    """A revealed dns_tier_allowed row is an allowed row, not a third bucket."""
    assert "routine.example" not in _domains(_report(signed_in, show_routine="1", status="blocked"))


def test_a_household_category_block_always_shows(signed_in, household):
    assert "tv.example" in _domains(_report(signed_in))  # dns_category_deny, no toggle


def test_a_bad_time_zone_falls_back_to_utc(signed_in, household):
    conn = db.get_conn()
    db.set_setting(conn, "household_time_zone", "Not/ARealZone")
    conn.close()
    view = _report(signed_in, **WEEK)
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    assert view["bars"][-1]["start"] == _iso(today)
    assert view["totals"]["total"] == 5


# ---- series names ----

def test_series_name_from_user_shows_and_written_back(signed_in, monkeypatch):
    kid = make_user()
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GR1', 'Solo Leveling')", (kid,))
    log_id = make_access_log_row("www.crunchyroll.com", user_id=kid, series_id="GR1", reason="show_not_approved")
    monkeypatch.setattr(cr_api, "series_title", lambda *a, **k: pytest.fail("cr_api must not be called"))
    row = _report(signed_in)["rows"][0]
    assert row["series_name"] == "Solo Leveling"
    assert _q("SELECT series_name FROM access_log WHERE id = ?", (log_id,)) == [("Solo Leveling",)]


def test_a_row_names_the_show_or_video_it_links_to(signed_in):
    """The Report's show and video names open on the service (internal #228):
    a YouTube row's series_id is a video id, any other is a show."""
    make_access_log_row("www.crunchyroll.com", series_id="GR1", series_name="Solo Leveling",
                        reason="show_not_approved")
    make_access_log_row("www.youtube-nocookie.com", series_id="vid1", series_name="A video",
                        reason="yt_not_approved")
    make_access_log_row("blocked.example")
    items = {row["domain"]: row["item"] for row in _report(signed_in)["rows"]}
    assert items == {
        "www.crunchyroll.com": {"integration": "crunchyroll", "kind": "show", "name": "Crunchyroll"},
        "www.youtube-nocookie.com": {"integration": "youtube", "kind": "video", "name": "YouTube"},
        "blocked.example": None,
    }


def test_series_lookups_are_capped(signed_in, monkeypatch):
    calls = []

    def title(series_id, timeout=5.0):
        calls.append(series_id)
        return f"Show {series_id}"

    monkeypatch.setattr(cr_api, "series_title", title)
    for i in range(15):
        make_access_log_row("www.crunchyroll.com", series_id=f"S{i:02d}", reason="show_not_approved")
    rows = _report(signed_in)["rows"]
    assert len(calls) == 12
    assert sum(1 for r in rows if r["series_name"]) == 12
    assert _q("SELECT COUNT(*) FROM access_log WHERE series_name LIKE 'Show %'") == [(12,)]


def test_a_failing_series_lookup_never_breaks_the_page(signed_in, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(cr_api, "series_title", boom)
    make_access_log_row("www.crunchyroll.com", series_id="GR9", reason="show_not_approved")
    assert _report(signed_in)["rows"][0]["series_name"] is None
    assert "RuntimeError: down" in caplog.text


def test_youtube_rows_are_never_sent_to_the_crunchyroll_api(signed_in, monkeypatch):
    """internal #166: a YouTube row keeps its video id in `series_id`."""
    monkeypatch.setattr(cr_api, "series_title", lambda *a, **k: pytest.fail("cr_api must not be called"))
    make_access_log_row("www.youtube-nocookie.com", series_id="dQw4w9WgXcQ", reason="yt_not_approved")
    assert _report(signed_in)["rows"][0]["series_name"] is None


def test_a_series_with_no_title_is_not_looked_up_again_on_the_next_load(signed_in, monkeypatch):
    calls = []

    def no_title(series_id, timeout=5.0):
        calls.append(series_id)
        return None

    monkeypatch.setattr(cr_api, "series_title", no_title)
    make_access_log_row("www.crunchyroll.com", series_id="GRNONE", reason="show_not_approved")
    _report(signed_in)
    _report(signed_in)
    assert calls == ["GRNONE"]


def test_a_missed_series_title_is_looked_up_again_after_the_retry_window(monkeypatch):
    from services import report

    now = [1000.0]
    monkeypatch.setattr(report.time, "monotonic", lambda: now[0])
    report.missed_titles.add("GRNONE")
    assert "GRNONE" in report.missed_titles

    now[0] += report.MissedTitles.RETRY_AFTER_SECONDS
    assert "GRNONE" not in report.missed_titles


# ---- approve: refusals ----

def test_approve_unknown_row_404(signed_in):
    assert _err(_approve(signed_in, 999), 404)["code"] == "report.approve.not_found"


def test_approve_bad_scope(signed_in):
    log_id = make_access_log_row(user_id=make_user())
    error = _err(_approve(signed_in, log_id, "household"))
    assert error["code"] == "report.approve.bad_scope" and error["field"] == "scope"


def test_unapprovable_keeps_the_request_pending(signed_in):
    """internal #115: refused before the pending flag is cleared."""
    log_id = make_access_log_row(user_id=make_user(), reason="blocked_shape", approval_requested_at=db.now_iso())
    error = _err(_approve(signed_in, log_id))
    assert error["code"] == "report.approve.unapprovable"
    assert error["params"] == {"reason": "blocked_shape"}
    assert "by design" in error["text"]
    assert _pending(log_id)


def test_a_rebinding_block_is_refused_and_points_at_the_protections_card(signed_in):
    log_id = make_access_log_row("10.0.0.1.nip.io", user_id=make_user(), reason="dns_rebinding_deny",
                                 approval_requested_at=db.now_iso())

    error = _err(_approve(signed_in, log_id))

    assert error["code"] == "report.approve.unapprovable"
    assert error["params"] == {"reason": "dns_rebinding_deny"}
    assert "DNS protections" in error["text"]
    assert _pending(log_id)
    row = {r["id"]: r for r in _report(signed_in)["rows"]}[log_id]
    assert (row["approvable"], row["blocked_by"]) == (False, None)


@pytest.mark.parametrize("scope, code", [
    ("user", "report.approve.no_user"), ("device", "report.approve.no_device"),
])
def test_missing_subject(signed_in, scope, code):
    log_id = make_access_log_row(username="(unauthenticated)")
    assert _err(_approve(signed_in, log_id, scope))["code"] == code


def test_a_group_is_not_an_approval_scope(signed_in):
    group = make_group()
    device = make_device(group_id=group)
    log_id = make_access_log_row("tracker.example", username="TV", device_id=device, reason="dns_hard_deny")

    assert _err(_approve(signed_in, log_id, "group"))["code"] == "report.approve.bad_scope"
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(0,)]


# ---- approve: shows ----

@pytest.fixture
def show_title(monkeypatch):
    monkeypatch.setattr(cr_api, "series_title", lambda series_id, timeout=5.0: "Ace Attorney")


def test_approve_show_for_the_kid(signed_in, show_title):
    kid = make_user()
    log_id = make_access_log_row("www.crunchyroll.com", user_id=kid, series_id="GX1", reason="show_not_approved",
                                 approval_requested_at=db.now_iso())
    body = _approve(signed_in, log_id).get_json()
    assert body == {"outcome": "approved", "notice": {
        "code": "report.approve.show_done", "text": "Approved Ace Attorney for kid1.",
        "params": {"name": "Ace Attorney", "who": "kid1"}, "level": "success"}}
    assert _q("SELECT user_id, series_name FROM user_shows") == [(kid, "Ace Attorney")]
    assert not _pending(log_id)


def test_approve_show_for_everyone_grants_every_user(signed_in, show_title):
    kid, other = make_user(), make_user("kid2", "Sam")
    log_id = make_access_log_row("www.crunchyroll.com", user_id=kid, series_id="GX1", reason="show_not_approved")
    body = _approve(signed_in, log_id, "global").get_json()
    assert body["notice"]["code"] == "report.approve.show_done_everyone"
    assert sorted(_q("SELECT user_id FROM user_shows WHERE series_id = 'GX1'")) == [(kid,), (other,)]


def test_show_for_a_device_is_refused(signed_in, show_title):
    device = make_device()
    log_id = make_access_log_row("www.crunchyroll.com", device_id=device, series_id="GX1",
                                 reason="show_not_approved", approval_requested_at=db.now_iso())
    assert _err(_approve(signed_in, log_id, "device"))["code"] == "report.approve.show_needs_person"
    assert _q("SELECT COUNT(*) FROM user_shows") == [(0,)]
    assert not _pending(log_id)  # cleared, as the classic page always did


# ---- approve: paths ----

def test_path_not_allowed_goes_to_review_with_the_query_stripped(signed_in):
    """internal #70: the plain path, not an already-converted pattern."""
    domain_id = make_domain(r"comics\.example")
    log_id = make_access_log_row("www.comics.example", user_id=make_user(), reason="path_not_allowed",
                                 path="/one-piece/ch1?page=2")
    assert _approve(signed_in, log_id).get_json() == {
        "outcome": "review_path", "domain_id": domain_id, "prefill_path": "/one-piece/ch1"}


def test_path_review_for_a_deleted_domain(signed_in):
    log_id = make_access_log_row("gone.example", user_id=make_user(), reason="path_not_allowed", path="/x")
    assert _err(_approve(signed_in, log_id), 404)["code"] == "report.approve.domain_gone"


# ---- approve: DNS-tier blocks ----

def test_bump_site_is_refused(signed_in):
    """internal #41: an Always Allow entry would skip the bump site's own rules."""
    make_domain(r"crunchyroll\.com", mode="bump")
    log_id = make_access_log_row("www.crunchyroll.com", user_id=make_user(), reason="dns_hard_deny")
    error = _err(_approve(signed_in, log_id))
    assert error["code"] == "report.approve.bump_site"
    assert error["params"] == {"domain": "www.crunchyroll.com"}
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(0,)]


def test_dns_block_becomes_an_always_allow_entry(signed_in):
    kid = make_user()
    log_id = make_access_log_row("app-measurement.com", user_id=kid, reason="dns_category_deny")
    body = _approve(signed_in, log_id).get_json()
    assert body["outcome"] == "approved"
    notice = body["notice"]
    assert notice["code"] == "report.approve.allowed"
    assert notice["params"] == {"domain": "app-measurement.com", "who": "kid1"}
    assert notice["followup"]["code"] in ("dns.apply.soon", "dns.apply.not_running")
    entry = _q("SELECT id, is_global FROM adguard_allowlist")
    assert len(entry) == 1 and entry[0][1] == 0
    assert _q("SELECT user_id FROM user_adguard_allowlist WHERE allowlist_id = ?", (entry[0][0],)) == [(kid,)]


def test_dns_block_for_everyone(signed_in):
    log_id = make_access_log_row("tracker.example", user_id=make_user(), reason="dns_tier_denied")
    assert _approve(signed_in, log_id, "global").get_json()["notice"]["code"] == "report.approve.allowed_everyone"
    assert _q("SELECT is_global FROM adguard_allowlist") == [(1,)]


def test_an_existing_entry_is_reused_however_it_was_escaped(signed_in):
    kid = make_user()
    entry = _exec("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
                  (r"edge-mqtt\.facebook\.com", db.now_iso()))
    log_id = make_access_log_row("edge-mqtt.facebook.com", user_id=kid, reason="dns_hard_deny")
    assert _approve(signed_in, log_id).get_json()["outcome"] == "approved"
    assert _q("SELECT id FROM adguard_allowlist") == [(entry,)]
    assert _q("SELECT user_id, allowlist_id FROM user_adguard_allowlist") == [(kid, entry)]


def test_a_dns_block_of_a_curated_splice_site_grants_the_domain(signed_in):
    """internal #45: Squid only honors the site's own grants."""
    kid = make_user()
    domain_id = make_domain(r"example\.com")
    log_id = make_access_log_row("www.example.com", user_id=kid, reason="dns_hard_deny")
    assert _approve(signed_in, log_id).get_json()["notice"]["code"] == "report.approve.domain_done"
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(0,)]
    assert _q("SELECT user_id FROM user_domains WHERE domain_id = ?", (domain_id,)) == [(kid,)]


def test_parent_category_block_asks_to_widen_and_keeps_the_request(signed_in):
    """internal #44: an allow for just the host can't beat the parent's rule."""
    _category("Social Media", r"tiktok\.com")
    kid = make_user()
    log_id = make_access_log_row("www.tiktok.com", user_id=kid, reason="dns_hard_deny",
                                 approval_requested_at=db.now_iso())
    assert _approve(signed_in, log_id).get_json() == {
        "outcome": "confirm_widen", "host": "www.tiktok.com", "parent": "tiktok.com",
        "categories": ["Social Media"], "label": "kid1", "label_kind": "name"}
    assert _pending(log_id)
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(0,)]
    # widen_to must be one of the offered parents.
    assert _approve(signed_in, log_id, widen_to="example.com").get_json()["outcome"] == "confirm_widen"
    body = _approve(signed_in, log_id, widen_to="TikTok.com").get_json()
    assert body["notice"]["code"] == "report.approve.allowed_parent"
    assert body["notice"]["params"] == {"parent": "tiktok.com", "who": "kid1"}
    assert body["notice"]["text"].startswith("Allowed all of tiktok.com for kid1.")
    assert not _pending(log_id)
    assert _q("SELECT pattern FROM adguard_allowlist") == [(r"tiktok\.com",)]


@pytest.mark.parametrize("scope, label, kind", [("global", "everyone", "everyone"), ("device", "TV", "name")])
def test_widen_labels(signed_in, scope, label, kind):
    _category("Social Media", "tiktok.com")
    device = make_device(label="TV")
    log_id = make_access_log_row("www.tiktok.com", username="TV", device_id=device, reason="dns_hard_deny")
    body = _approve(signed_in, log_id, scope).get_json()
    assert (body["label"], body["label_kind"]) == (label, kind)


def test_pattern_in_an_allowlist_group_keeps_the_request(signed_in):
    """internal #27: the group decides who its domains apply to."""
    group_id = _exec("INSERT INTO allowlist_groups (name, created_at) VALUES ('Messenger Kids', ?)", (db.now_iso(),))
    _exec("INSERT INTO adguard_allowlist (pattern, is_global, created_at, allowlist_group_id) VALUES (?,0,?,?)",
          (r"edge-mqtt\.facebook\.com", db.now_iso(), group_id))
    log_id = make_access_log_row("edge-mqtt.facebook.com", user_id=make_user(), reason="dns_hard_deny",
                                 approval_requested_at=db.now_iso())
    body = _approve(signed_in, log_id).get_json()
    assert body["outcome"] == "in_allowlist_group" and body["group_id"] == group_id
    assert body["notice"]["code"] == "report.approve.in_group"
    assert body["notice"]["level"] == "error"
    assert body["notice"]["params"] == {"domain": "edge-mqtt.facebook.com", "group": "Messenger Kids"}
    assert _pending(log_id)
    assert _q("SELECT COUNT(*) FROM user_adguard_allowlist") == [(0,)]


# ---- approve: domain grants ----

def test_unknown_domain_is_created_and_granted_to_the_kid(signed_in):
    kid = make_user()
    log_id = make_access_log_row("new.example", user_id=kid, approval_requested_at=db.now_iso())
    body = _approve(signed_in, log_id).get_json()
    assert body["notice"] == {"code": "report.approve.domain_done", "text": "Approved new.example for kid1.",
                              "params": {"domain": "new.example", "who": "kid1"}, "level": "success"}
    (domain_id, mode, is_global), = _q("SELECT id, mode, is_global FROM domains")
    assert (mode, is_global) == ("splice", 0)
    assert _q("SELECT user_id FROM user_domains WHERE domain_id = ?", (domain_id,)) == [(kid,)]
    assert not _pending(log_id)


def test_existing_domain_for_everyone_and_device(signed_in):
    domain_id = make_domain(r"site\.example")
    device = make_device()
    log_id = make_access_log_row("www.site.example", username="TV", device_id=device)
    assert _approve(signed_in, log_id, "device").get_json()["notice"]["code"] == "report.approve.domain_done"
    assert _q("SELECT device_id FROM device_domains WHERE domain_id = ?", (domain_id,)) == [(device,)]
    assert _approve(signed_in, log_id, "global").get_json()["notice"]["code"] == "report.approve.domain_done_everyone"
    assert _q("SELECT is_global FROM domains WHERE id = ?", (domain_id,)) == [(1,)]


def test_approve_validates_the_body(signed_in):
    assert _err(signed_in.post("/api/v1/report/approve", json={"scope": "user"}))["code"] == "validation.required"


# ---- dismiss ----

def test_dismiss_clears_the_request_and_grants_nothing(signed_in):
    log_id = make_access_log_row(user_id=make_user(), approval_requested_at=db.now_iso())
    resp = signed_in.post("/api/v1/report/dismiss", json={"log_id": log_id})
    assert resp.status_code == 200
    assert resp.get_json()["notice"]["code"] == "report.dismiss.done"
    assert not _pending(log_id)
    assert _q("SELECT COUNT(*) FROM user_domains") == [(0,)]
    assert _waiting(signed_in) == []


# ---- the DNS activity section (internal #500) ----

def _technitium(monkeypatch, directory):
    from technitium_fakes import FakeTechnitiumApi, use_token
    use_token(monkeypatch, directory)
    return FakeTechnitiumApi().install(monkeypatch)


def test_dns_activity_follows_the_reports_person_and_asks_technitium_for_its_period(signed_in, monkeypatch, tmp_path):
    api = _technitium(monkeypatch, tmp_path)
    alex = make_user("kid1", "Alex")
    phone = make_device("aa:bb:cc:dd:ee:11", user_id=alex, label="Phone")
    hour = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
    _exec("INSERT INTO traffic_counts (hour, device_id, kind, name, count) VALUES (?,?,?,?,?)",
          (hour, phone, "allowed", "", 40))
    _exec("INSERT INTO traffic_counts (hour, device_id, kind, name, count) VALUES (?,?,?,?,?)",
          (hour, 0, "allowed", "", 500))

    view = signed_in.get(f"/api/v1/report/dns-activity?target=user:{alex}&range=24h").get_json()

    assert view["traffic"]["lookups"]["count"] == 40
    assert view["traffic"]["devices"] == [{"device_id": phone, "name": "Phone", "lookups": 40, "blocked": 0}]
    assert view["household"]["available"] is True and view["household"]["cached_entries"] == 4321
    assert api.requests[0]["form"]["type"] == "Custom"


def test_dns_activity_without_a_token_still_shows_the_counts(signed_in):
    view = signed_in.get("/api/v1/report/dns-activity").get_json()
    assert view["household"] == {"available": False, "reason": "not_configured"}
    assert "lookups" in view["traffic"]


def test_clearing_the_dns_cache(signed_in, monkeypatch, tmp_path):
    assert _err(signed_in.post("/api/v1/report/dns-cache/clear", json={}), 503)["code"] == (
        "report.dns_cache.not_configured")

    api = _technitium(monkeypatch, tmp_path)
    resp = signed_in.post("/api/v1/report/dns-cache/clear", json={})

    assert resp.get_json()["notice"]["code"] == "report.dns_cache.cleared"
    assert api.paths() == ["/api/cache/flush"]


def test_dns_activity_and_the_cache_need_a_session(api_client):
    assert api_client.get("/api/v1/report/dns-activity").status_code == 401
    assert api_client.post("/api/v1/report/dns-cache/clear", json={}).status_code in (401, 403)
