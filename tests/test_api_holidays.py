"""The Holidays API (internal #276, the internal design notes): holidays, their
dates, the "Snow Day today" action and the clash check."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

import db
from api_factories import make_device, make_group, make_schedule, make_user

NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}
EVERYONE = {**NOBODY, "is_global": True}
TODAY = date(2026, 10, 13)


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


@pytest.fixture(autouse=True)
def _fixed_today(monkeypatch, api_app):
    import webapi.holidays

    monkeypatch.setattr(webapi.holidays, "_today", lambda conn: TODAY)


def _holiday(signed_in, name="Christmas", day_type="sat", access=EVERYONE):
    resp = signed_in.post("/api/v1/holidays", json={"name": name, "day_type": day_type, "access": access})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["id"]


def _add_dates(signed_in, holiday_id, start, end, yearly=False):
    return signed_in.post(f"/api/v1/holidays/{holiday_id}/dates",
                          json={"start": start, "end": end, "yearly": yearly})


def test_the_holidays_api_needs_a_signed_in_admin(api_client):
    assert api_client.get("/api/v1/holidays").status_code == 401


def test_a_holiday_is_created_with_no_dates_and_listed(signed_in):
    holiday_id = _holiday(signed_in)

    items = signed_in.get("/api/v1/holidays").get_json()["items"]

    assert items == [{"id": holiday_id, "name": "Christmas", "day_type": "sat", "access": EVERYONE,
                      "dates": [], "active_today": False}]
    assert _q("SELECT source, message FROM system_events WHERE source = 'holidays'") == [
        ("holidays", 'Holiday "Christmas" added by admin.')
    ]


@pytest.mark.parametrize("body, code", [
    ({"name": "", "day_type": "sat", "access": EVERYONE}, "holidays.name.required"),
    ({"name": "Break", "day_type": "mon", "access": EVERYONE}, "holidays.day_type.invalid"),
    ({"name": "Break", "day_type": "sat", "access": NOBODY}, "holidays.access.none"),
])
def test_a_holiday_needs_a_name_a_weekend_day_and_someone_to_apply_to(signed_in, body, code):
    assert _err(signed_in.post("/api/v1/holidays", json=body))["code"] == code


def test_two_holidays_cannot_share_a_name(signed_in):
    _holiday(signed_in)
    resp = signed_in.post("/api/v1/holidays", json={"name": "Christmas", "day_type": "sun", "access": EVERYONE})

    assert _err(resp, 409)["code"] == "holidays.name.taken"


def test_dates_are_added_and_show_whether_they_are_past_current_or_upcoming(signed_in):
    holiday_id = _holiday(signed_in, "Breaks")
    _add_dates(signed_in, holiday_id, "2026-04-06", "2026-04-10")
    _add_dates(signed_in, holiday_id, "2026-10-12", "2026-10-16")
    _add_dates(signed_in, holiday_id, "2026-12-21", "2027-01-01")
    _add_dates(signed_in, holiday_id, "2026-01-01", "2026-01-01", yearly=True)

    holiday = signed_in.get(f"/api/v1/holidays/{holiday_id}").get_json()["holiday"]

    assert [(d["start"], d["status"], d["yearly"]) for d in holiday["dates"]] == [
        ("2026-01-01", "upcoming", True),
        ("2026-04-06", "past", False),
        ("2026-10-12", "current", False),
        ("2026-12-21", "upcoming", False),
    ]
    assert holiday["active_today"] is True


@pytest.mark.parametrize("start, end, code", [
    ("2026-13-01", "2026-13-02", "holidays.dates.invalid"),
    ("2026-10-14", "2026-10-13", "holidays.dates.backwards"),
    ("2026-01-01", "2027-01-02", "holidays.dates.too_long"),
])
def test_dates_that_make_no_sense_are_refused(signed_in, start, end, code):
    holiday_id = _holiday(signed_in)

    assert _err(_add_dates(signed_in, holiday_id, start, end))["code"] == code


def test_a_yearly_range_must_be_shorter_than_a_year(signed_in):
    holiday_id = _holiday(signed_in)

    assert _err(_add_dates(signed_in, holiday_id, "2026-01-01", "2026-12-31", yearly=True))["code"] == \
        "holidays.dates.too_long"


def test_snow_day_today_adds_today_only_and_start_now_runs_until_a_date(signed_in):
    snow = _holiday(signed_in, "Snow Day", "sun")
    sick = _holiday(signed_in, "Sick", "sun", access={**NOBODY, "user_ids": [make_user()]})

    assert signed_in.post(f"/api/v1/holidays/{snow}/today", json={}).status_code == 201
    assert signed_in.post(f"/api/v1/holidays/{sick}/today", json={"until": "2026-10-15"}).status_code == 201

    assert _q("SELECT holiday_id, start_date, end_date FROM holiday_dates ORDER BY holiday_id") == [
        (snow, "2026-10-13", "2026-10-13"), (sick, "2026-10-13", "2026-10-15"),
    ]


def test_two_holidays_for_everyone_cannot_cover_the_same_date(signed_in):
    christmas = _holiday(signed_in, "Christmas")
    snow = _holiday(signed_in, "Snow Day", "sun")
    _add_dates(signed_in, christmas, "2026-12-24", "2027-01-01", yearly=True)

    error = _err(_add_dates(signed_in, snow, "2030-12-31", "2030-12-31"), 409)

    assert error["code"] == "holidays.dates.clash"
    assert error["params"] == {"name": "Christmas", "start": "2026-12-24", "end": "2027-01-01"}
    assert _q("SELECT COUNT(*) FROM holiday_dates WHERE holiday_id = ?", (snow,)) == [(0,)]


def test_a_holiday_for_one_person_may_overlap_one_for_everyone(signed_in):
    alex = make_user()
    christmas = _holiday(signed_in, "Christmas")
    alex_day = _holiday(signed_in, "Alex's day", "sun", access={**NOBODY, "user_ids": [alex]})
    _add_dates(signed_in, christmas, "2026-12-21", "2027-01-01")

    assert _add_dates(signed_in, alex_day, "2026-12-24", "2026-12-24").status_code == 201


def test_widening_who_a_holiday_is_for_is_checked_for_clashes_too(signed_in):
    alex = make_user()
    christmas = _holiday(signed_in, "Christmas")
    alex_day = _holiday(signed_in, "Alex's day", "sun", access={**NOBODY, "user_ids": [alex]})
    _add_dates(signed_in, christmas, "2026-12-21", "2027-01-01")
    _add_dates(signed_in, alex_day, "2026-12-24", "2026-12-24")

    resp = signed_in.put(f"/api/v1/holidays/{alex_day}",
                         json={"name": "Alex's day", "day_type": "sun", "access": EVERYONE})

    assert _err(resp, 409)["code"] == "holidays.dates.clash"
    assert _q("SELECT is_global FROM holidays WHERE id = ?", (alex_day,)) == [(0,)]


def test_a_holiday_is_renamed_and_retargeted_in_one_save(signed_in):
    alex = make_user()
    holiday_id = _holiday(signed_in)

    resp = signed_in.put(f"/api/v1/holidays/{holiday_id}",
                         json={"name": "Winter break", "day_type": "sun", "access": {**NOBODY, "user_ids": [alex]}})

    assert resp.status_code == 200, resp.get_json()
    assert _q("SELECT name, day_type, is_global FROM holidays") == [("Winter break", "sun", 0)]
    assert _q("SELECT user_id FROM holiday_users") == [(alex,)]


def test_a_person_deleted_since_the_page_loaded_leaves_the_holiday_unchanged(signed_in):
    holiday_id = _holiday(signed_in)

    resp = signed_in.put(f"/api/v1/holidays/{holiday_id}",
                         json={"name": "Christmas", "day_type": "sat", "access": {**NOBODY, "user_ids": [999]}})

    assert _err(resp, 409)["code"] == "common.stale_selection"
    assert _q("SELECT is_global FROM holidays") == [(1,)]


def test_dates_are_copied_to_next_year_and_removed(signed_in):
    holiday_id = _holiday(signed_in, "Spring break")
    dates_id = _add_dates(signed_in, holiday_id, "2028-02-28", "2028-03-03").get_json()["id"]

    copied = signed_in.post(f"/api/v1/holidays/{holiday_id}/dates/{dates_id}/next-year")
    assert copied.status_code == 201, copied.get_json()
    assert signed_in.delete(f"/api/v1/holidays/{holiday_id}/dates/{dates_id}").status_code == 200

    assert _q("SELECT start_date, end_date FROM holiday_dates") == [("2029-02-28", "2029-03-04")]


def test_yearly_dates_are_not_copied_to_next_year(signed_in):
    holiday_id = _holiday(signed_in)
    dates_id = _add_dates(signed_in, holiday_id, "2026-12-25", "2026-12-25", yearly=True).get_json()["id"]

    resp = signed_in.post(f"/api/v1/holidays/{holiday_id}/dates/{dates_id}/next-year")

    assert _err(resp, 409)["code"] == "holidays.dates.already_yearly"


def test_dates_of_another_holiday_are_not_found_under_this_one(signed_in):
    christmas = _holiday(signed_in)
    other = _holiday(signed_in, "Other")
    dates_id = _add_dates(signed_in, christmas, "2026-12-25", "2026-12-25").get_json()["id"]

    assert _err(signed_in.delete(f"/api/v1/holidays/{other}/dates/{dates_id}"), 404)["code"] == \
        "holidays.dates.not_found"


def test_deleting_a_holiday_removes_its_dates_and_is_recorded(signed_in):
    holiday_id = _holiday(signed_in)
    _add_dates(signed_in, holiday_id, "2026-12-25", "2026-12-25")

    assert signed_in.delete(f"/api/v1/holidays/{holiday_id}").status_code == 200

    assert _q("SELECT COUNT(*) FROM holiday_dates") == [(0,)]
    assert _q("SELECT message FROM system_events WHERE source = 'holidays' ORDER BY id DESC LIMIT 1") == [
        ('Holiday "Christmas" deleted by admin.',)
    ]
    assert _err(signed_in.get(f"/api/v1/holidays/{holiday_id}"), 404)["code"] == "holidays.not_found"


def _bedtime_and_school(alex):
    make_schedule("Bedtime", windows=(("sun,mon,tue,wed,thu", "21:00", "07:00"), ("fri,sat", "22:00", "08:00")),
                  is_global=1)
    make_schedule("School", user_ids=(alex,))


def test_the_preview_of_a_holiday_date_lists_the_windows_its_day_type_starts(signed_in):
    _bedtime_and_school(make_user())
    holiday_id = _holiday(signed_in, "Snow Day", "sun")
    _add_dates(signed_in, holiday_id, "2026-10-13", "2026-10-13")

    preview = signed_in.get(f"/api/v1/holidays/{holiday_id}/preview?date=2026-10-13").get_json()

    assert preview["covered"] is True and preview["day"] == "sun"
    assert [(s["name"], s["windows"]) for s in preview["schedules"]] == [
        ("Bedtime", [{"start_time": "21:00", "end_time": "07:00"}]),
    ]


def test_the_preview_of_any_other_date_is_its_normal_weekday(signed_in):
    _bedtime_and_school(make_user())
    holiday_id = _holiday(signed_in, "Snow Day", "sun")
    _add_dates(signed_in, holiday_id, "2026-10-13", "2026-10-13")

    preview = signed_in.get(f"/api/v1/holidays/{holiday_id}/preview?date=2026-10-14").get_json()

    assert preview["covered"] is False and preview["day"] == "wed"
    assert [s["name"] for s in preview["schedules"]] == ["Bedtime", "School"]


def test_a_holiday_for_some_people_previews_only_the_schedules_that_could_reach_them(signed_in):
    _bedtime_and_school(make_user())
    sam = make_user("kid2", "Sam")
    holiday_id = _holiday(signed_in, "Sam's trip", "sat", {**NOBODY, "user_ids": [sam]})

    preview = signed_in.get(f"/api/v1/holidays/{holiday_id}/preview?date=2026-10-14").get_json()

    assert [s["name"] for s in preview["schedules"]] == ["Bedtime"]


def test_a_preview_needs_a_date_and_a_holiday_that_exists(signed_in):
    holiday_id = _holiday(signed_in)

    assert _err(signed_in.get(f"/api/v1/holidays/{holiday_id}/preview?date=soon"))["code"] == \
        "holidays.preview.invalid"
    assert _err(signed_in.get("/api/v1/holidays/999/preview?date=2026-10-13"), 404)["code"] == \
        "holidays.not_found"


def test_the_person_and_device_pages_name_the_holiday_they_are_on_today(signed_in):
    alex, sam = make_user(), make_user("kid2", "Sam")
    tablet = make_device(label="Tablet", user_id=alex)
    group = make_group()
    holiday_id = _holiday(signed_in, "Snow Day", "sun", {**NOBODY, "user_ids": [alex]})
    today = date.today()
    _add_dates(signed_in, holiday_id, (today - timedelta(days=1)).isoformat(),
               (today + timedelta(days=1)).isoformat())
    snow_day = {"id": holiday_id, "name": "Snow Day", "day_type": "sun"}

    assert signed_in.get(f"/api/v1/users/{alex}").get_json()["holiday"] == snow_day
    assert signed_in.get(f"/api/v1/devices/{tablet}").get_json()["holiday"] == snow_day
    assert signed_in.get(f"/api/v1/users/{sam}").get_json()["holiday"] is None
    assert signed_in.get(f"/api/v1/groups/{group}").get_json()["holiday"] is None
