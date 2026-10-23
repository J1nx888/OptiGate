"""POST/DELETE /api/v1/schedule-overrides (the internal planning notes section 4)."""
from __future__ import annotations

import zoneinfo
from datetime import datetime, timedelta, timezone

import pytest

import db
from api_factories import make_device, make_schedule, make_user

EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"


def _rows():
    conn = db.get_conn()
    try:
        return conn.execute("SELECT * FROM schedule_overrides ORDER BY id").fetchall()
    finally:
        conn.close()


def _post(signed_in, **body):
    return signed_in.post("/api/v1/schedule-overrides", json=body)


def _error(resp):
    assert resp.status_code >= 400, resp.get_json()
    return resp.get_json()["error"]


def _day(moment):
    return ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[moment.weekday()]


def test_for_minutes_writes_one_row(signed_in):
    alex = make_user("kid1")
    school = make_schedule("School", user_ids=[alex])
    resp = _post(signed_in, schedule_id=school, target=f"user:{alex}", duration_minutes=30)
    assert resp.status_code == 201
    notice = resp.get_json()["notice"]
    assert notice["code"] == "overrides.add.done" and notice["text"] == '"School" forced active for 30 minutes.'
    assert notice["params"]["name"] == "School" and notice["params"]["expires_at"].endswith("Z")
    rows = _rows()
    assert len(rows) == 1 and rows[0]["user_id"] == alex and rows[0]["expires_at"] == notice["params"]["expires_at"]
    remaining = datetime.strptime(rows[0]["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) \
        - datetime.now(timezone.utc)
    assert timedelta(minutes=29) < remaining <= timedelta(minutes=30)


def test_a_new_override_replaces_the_old_one_for_that_target(signed_in):
    alex = make_user("kid1")
    school = make_schedule("School", user_ids=[alex])
    free = make_schedule("Free Time", is_global=1)
    _post(signed_in, schedule_id=school, target=f"user:{alex}", duration_minutes=30)
    _post(signed_in, schedule_id=free, target=f"user:{alex}", duration_minutes=60)
    rows = _rows()
    assert len(rows) == 1 and rows[0]["schedule_id"] == free


def test_until_time_wins_over_minutes(signed_in):
    device = make_device()
    free = make_schedule("Free Time", is_global=1)
    conn = db.get_conn()
    db.set_setting(conn, "household_time_zone", "America/New_York")
    conn.close()
    ny = zoneinfo.ZoneInfo("America/New_York")
    target = (datetime.now(ny) + timedelta(hours=3)).strftime("%H:%M")
    resp = _post(signed_in, schedule_id=free, target=f"device:{device}", duration_minutes=30, until_time=target)
    assert resp.status_code == 201
    expires = datetime.strptime(_rows()[0]["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert expires.astimezone(ny).strftime("%H:%M") == target


def test_until_a_time_already_past_rolls_to_tomorrow():
    from services import overrides
    ny = zoneinfo.ZoneInfo("America/New_York")
    now = datetime(2026, 9, 24, 21, 0, tzinfo=ny).astimezone(timezone.utc)
    ends = overrides.next_wall_clock("07:00", ny, now)
    assert ends == datetime(2026, 9, 25, 7, 0, tzinfo=ny)
    assert overrides.wall_clock_label(ends, now) == "7:00 AM EDT tomorrow"


def test_until_it_starts_on_its_own(signed_in):
    device = make_device()
    starts = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(second=0, microsecond=0)
    free = make_schedule("Free Time", is_global=1, windows=[
        (_day(starts), starts.strftime("%H:%M"), (starts + timedelta(hours=1)).strftime("%H:%M"))])
    resp = _post(signed_in, schedule_id=free, target=f"device:{device}", duration_minutes=30,
                 until_time="23:59", until_start=True)
    assert resp.status_code == 201, resp.get_json()
    assert _rows()[0]["expires_at"] == starts.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert "until it starts on its own at" in resp.get_json()["notice"]["text"]


def test_unknown_schedule_is_404(signed_in):
    resp = _post(signed_in, schedule_id=999, target="user:1", duration_minutes=30)
    assert resp.status_code == 404 and _error(resp)["code"] == "schedules.not_found"


def test_already_running(signed_in):
    device = make_device()
    always = make_schedule("Always", is_global=1, windows=[(EVERY_DAY, "00:00", "00:00")])
    error = _error(_post(signed_in, schedule_id=always, target=f"device:{device}", until_start=True))
    assert error["code"] == "overrides.already_running" and error["params"] == {"name": "Always"}


def test_no_start_within_a_day(signed_in):
    device = make_device()
    two_days = datetime.now(timezone.utc) + timedelta(days=2)
    rare = make_schedule("Rare", is_global=1, windows=[(_day(two_days), "12:00", "13:00")])
    error = _error(_post(signed_in, schedule_id=rare, target=f"device:{device}", until_start=True))
    assert error["code"] == "overrides.no_start_within_day"


@pytest.mark.parametrize("body, code, field", [
    ({"until_time": "99:99"}, "overrides.bad_until_time", "until_time"),
    ({"duration_minutes": 0}, "overrides.bad_duration", "duration_minutes"),
    ({"duration_minutes": 1441}, "overrides.bad_duration", "duration_minutes"),
    ({}, "overrides.bad_duration", "duration_minutes"),
])
def test_bad_end(signed_in, body, code, field):
    alex = make_user("kid1")
    school = make_schedule("School", user_ids=[alex])
    error = _error(_post(signed_in, schedule_id=school, target=f"user:{alex}", **body))
    assert (error["code"], error["field"]) == (code, field)
    assert _rows() == []


@pytest.mark.parametrize("target", ["", "kid:1", "user:", "user:x"])
def test_no_target(signed_in, target):
    school = make_schedule("School", is_global=1)
    resp = _post(signed_in, schedule_id=school, target=target or " ", duration_minutes=30)
    error = _error(resp)
    assert error["code"] in ("overrides.no_target", "validation.required")
    assert error["field"] == "target"


def test_not_assigned(signed_in):
    alex, sam = make_user("kid1"), make_user("kid2")
    school = make_schedule("School", user_ids=[sam])
    error = _error(_post(signed_in, schedule_id=school, target=f"user:{alex}", duration_minutes=30))
    assert error["code"] == "overrides.not_assigned" and error["params"] == {"name": "School"}
    assert _rows() == []


def test_cancel(signed_in):
    alex = make_user("kid1")
    school = make_schedule("School", user_ids=[alex])
    _post(signed_in, schedule_id=school, target=f"user:{alex}", duration_minutes=30)
    resp = signed_in.delete(f"/api/v1/schedule-overrides/{_rows()[0]['id']}")
    assert resp.get_json()["notice"]["code"] == "overrides.cancel.done"
    assert _rows() == []


def test_overrides_need_session_and_csrf(api_client, signed_in):
    assert api_client.delete("/api/v1/schedule-overrides/1").status_code in (401, 403)
    assert signed_in.client.post("/api/v1/schedule-overrides", json={}).status_code == 403
