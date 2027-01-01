"""The Schedules API (the internal planning notes section 4)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
import matching
from api_factories import make_device, make_group, make_schedule, make_user

NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}
EVERYONE = {**NOBODY, "is_global": True}
SCHOOL_DAYS = {"days": ["mon", "tue", "wed", "thu", "fri"], "start_time": "08:00", "end_time": "15:00"}


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        cur = conn.execute(sql, params)
        return cur.lastrowid
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def _category(name):
    return _exec("INSERT INTO categories (name, is_global, created_at) VALUES (?, 0, ?)", (name, db.now_iso()))


def _add(signed_in, name="Bedtime", windows=None, **extra):
    body = {"name": name, "windows": windows if windows is not None else [SCHOOL_DAYS], "time_zone": "UTC",
            "lockout_all": False, "is_fallback": False, **extra}
    return signed_in.post("/api/v1/schedules", json=body)


def _put(signed_in, schedule_id, **over):
    body = {"name": "School", "windows": [SCHOOL_DAYS], "time_zone": "UTC", "lockout_all": False,
            "is_fallback": False, "access": NOBODY, "category_ids": None, **over}
    return signed_in.put(f"/api/v1/schedules/{schedule_id}", json=body)


# ---- windows ----

@pytest.mark.parametrize("windows, code", [
    ([{"days": [], "start_time": "08:00", "end_time": "09:00"}], "schedules.windows.no_day"),
    ([{"days": ["mon"], "start_time": "", "end_time": "09:00"}], "schedules.windows.no_time"),
    ([{"days": ["mon"], "start_time": "24:00", "end_time": "09:00"}], "schedules.windows.no_time"),
    ([{"days": ["mon"], "start_time": "8:00", "end_time": "09:00"}], "schedules.windows.no_time"),
    ([], "schedules.windows.none"),
])
def test_window_rules(signed_in, windows, code):
    error = _err(_add(signed_in, windows=windows))
    assert error["code"] == code and error["field"] == "windows"
    assert _q("SELECT COUNT(*) FROM schedules") == [(0,)]


def test_more_than_twenty_windows_are_refused_and_duplicates_dropped(signed_in):
    many = [{"days": ["mon"], "start_time": f"{h:02d}:00", "end_time": f"{h:02d}:30"} for h in range(21)]
    error = _err(_add(signed_in, windows=many))
    assert error["code"] == "schedules.windows.over_limit" and error["params"] == {"max": 20}
    resp = _add(signed_in, windows=[SCHOOL_DAYS, SCHOOL_DAYS, {**SCHOOL_DAYS, "days": ["fri", "mon"]}])
    assert resp.status_code == 201
    assert _q("SELECT days_of_week, start_time, end_time FROM schedule_windows") == [
        ("mon,tue,wed,thu,fri", "08:00", "15:00"), ("mon,fri", "08:00", "15:00")]


# ---- add ----

def test_add_needs_a_name_a_real_zone_and_a_unique_name(signed_in):
    assert _err(_add(signed_in, name="  "))["code"] == "schedules.name.required"
    error = _err(_add(signed_in, time_zone="Mars/Olympus"))
    assert error["code"] == "schedules.time_zone.invalid" and error["field"] == "time_zone"
    resp = _add(signed_in, name="Bedtime", time_zone="America/New_York", lockout_all=True, is_fallback=True)
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["notice"]["code"] == "schedules.add.done" and body["notice"]["params"] == {"name": "Bedtime"}
    assert _q("SELECT id, time_zone, lockout_all, is_fallback, is_global FROM schedules") == [
        (body["id"], "America/New_York", 1, 1, 0)]
    assert _err(_add(signed_in, name="Bedtime"), 409)["code"] == "schedules.add.duplicate"


NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}


def test_add_can_say_who_it_is_for(signed_in):
    ava, tablet = make_user("ava", "Ava"), make_device(label="Tablet")
    added = _add(signed_in, name="Homework", access={**NOBODY, "user_ids": [ava], "device_ids": [tablet]})
    assert added.status_code == 201, added.get_json()
    schedule = added.get_json()["id"]
    assert _q("SELECT schedule_id, user_id FROM schedule_users") == [(schedule, ava)]
    assert _q("SELECT schedule_id, device_id FROM schedule_devices") == [(schedule, tablet)]
    assert [s["name"] for s in signed_in.get(f"/api/v1/users/{ava}").get_json()["schedules"]] == ["Homework"]


def test_add_for_someone_deleted_since_leaves_no_schedule_behind(signed_in):
    ava = make_user("ava", "Ava")
    error = _err(_add(signed_in, name="Homework", access={**NOBODY, "user_ids": [ava, 999]}), 409)
    assert error["code"] == "common.stale_selection"
    assert _q("SELECT COUNT(*) FROM schedules") == [(0,)]
    assert _q("SELECT COUNT(*) FROM schedule_users") == [(0,)]


# ---- list / detail ----

def test_list_rows_overrides_and_gaps(signed_in):
    alex = make_user("kid1", "Alex")
    school = make_schedule("School", user_ids=[alex])
    make_schedule("Bedtime", is_global=1, lockout_all=1)
    until = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _exec("INSERT INTO schedule_overrides (schedule_id, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
          (school, alex, until, db.now_iso()))
    body = signed_in.get("/api/v1/schedules").get_json()
    assert [(s["name"], s["is_global"], s["lockout_all"]) for s in body["items"]] == [
        ("Bedtime", True, True), ("School", False, False)]
    assert body["items"][1]["windows"] == [
        {"days": ["mon", "tue", "wed", "thu", "fri"], "start_time": "08:00", "end_time": "15:00"}]
    assert [s["applies_to"] for s in body["items"]] == [
        {"is_global": True, "users": [], "groups": [], "devices": []},
        {"is_global": False, "users": ["Alex"], "groups": [], "devices": []}]
    assert body["active_overrides"] == [{"id": 1, "schedule_name": "School", "target_label": "Alex",
                                         "target_kind": "user", "expires_at": until}]
    (gap,) = [g for g in body["coverage_gaps"] if g["label"] == "Alex"]
    assert gap["kind"] == "user" and gap["gaps"][0]["start"].endswith("Z")
    assert "household_time_zone" in body


def test_detail_and_404(signed_in):
    alex = make_user("kid1")
    social = _category("Social")
    school = make_schedule("School", user_ids=[alex])
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, social))
    body = signed_in.get(f"/api/v1/schedules/{school}").get_json()
    assert body["schedule"]["name"] == "School" and body["category_ids"] == [social]
    assert body["access"] == {**NOBODY, "user_ids": [alex]}
    assert body["all_categories"] == [{"id": social, "name": "Social", "always": {"everyone": False, "names": []}}]
    assert isinstance(body["coverage_gaps"], list)
    assert _err(signed_in.get("/api/v1/schedules/999"), 404)["code"] == "schedules.not_found"
    assert _err(_put(signed_in, 999), 404)["code"] == "schedules.not_found"
    assert _err(signed_in.delete("/api/v1/schedules/999"), 404)["code"] == "schedules.not_found"


# ---- the merged save ----

def test_detail_says_who_each_category_blocks_at_all_times(signed_in):
    alex = make_user("kid1", "Alex")
    tvs = make_group("TVs")
    tablet = make_device(label="Tablet")
    everyone = _exec("INSERT INTO categories (name, is_global, created_at) VALUES ('Games', 1, ?)", (db.now_iso(),))
    some = _category("Social")
    _exec("INSERT INTO category_devices (category_id, device_id) VALUES (?, ?)", (some, tablet))
    _exec("INSERT INTO category_groups (category_id, group_id) VALUES (?, ?)", (some, tvs))
    _exec("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (some, alex))
    off = _exec("INSERT INTO categories (name, is_global, service_id, service_enabled, created_at) "
                "VALUES ('Reddit', 1, 'reddit', 0, ?)", (db.now_iso(),))
    school = make_schedule("School", user_ids=[alex])

    body = signed_in.get(f"/api/v1/schedules/{school}").get_json()

    always = {c["id"]: c["always"] for c in body["all_categories"]}
    assert always[everyone] == {"everyone": True, "names": []}
    assert always[some] == {"everyone": False, "names": ["Alex", "TVs", "Tablet"]}
    assert always[off] == {"everyone": False, "names": []}


def test_update_saves_everything_at_once(signed_in):
    alex, tablet = make_user("kid1"), make_device("aa:bb:cc:dd:ee:01")
    social = _category("Social")
    school = make_schedule("School")
    resp = _put(signed_in, school, name=" School days ", time_zone="Europe/London", is_fallback=True,
                windows=[{"days": ["sat"], "start_time": "07:00", "end_time": "21:30"}],
                access={**NOBODY, "user_ids": [alex], "device_ids": [tablet]}, category_ids=[social])
    assert resp.get_json()["notice"]["code"] == "schedules.update.done"
    assert _q("SELECT name, time_zone, is_fallback FROM schedules") == [("School days", "Europe/London", 1)]
    assert _q("SELECT days_of_week, start_time, end_time FROM schedule_windows") == [("sat", "07:00", "21:30")]
    assert _q("SELECT user_id FROM schedule_users") == [(alex,)]
    assert _q("SELECT device_id FROM schedule_devices") == [(tablet,)]
    assert _q("SELECT category_id FROM schedule_categories") == [(social,)]


def _choose(schedule_id, **target):
    (column, target_id), = target.items()
    until = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _exec(f"INSERT INTO schedule_overrides (schedule_id, {column}, expires_at, created_at) VALUES (?, ?, ?, ?)",
          (schedule_id, target_id, until, db.now_iso()))


def test_a_child_taken_off_a_schedule_gets_their_bedtime_back(signed_in):
    """internal #823: the leftover choice held every other schedule back until it ran out."""
    alex, sam = make_user("kid1"), make_user("kid2")
    free = make_schedule("Free time", user_ids=[alex, sam])
    always = (("mon,tue,wed,thu,fri,sat,sun", "00:00", "00:00"),)
    bedtime = make_schedule("Bedtime", windows=always, lockout_all=1, is_global=1)
    _choose(free, user_id=alex)
    _choose(free, user_id=sam)

    _put(signed_in, free, name="Free time", access={**NOBODY, "user_ids": [sam]})

    assert _q("SELECT user_id FROM schedule_overrides") == [(sam,)]
    active = signed_in.get(f"/api/v1/users/{alex}").get_json()["active_schedules"]
    assert [s["id"] for s in active] == [bedtime]


def test_changing_who_several_schedules_cover_ends_only_the_leftover_choices(signed_in):
    alex, tvs, tablet = make_user("kid1"), make_group("TVs"), make_device("aa:bb:cc:dd:ee:01")
    moved = make_schedule("Moved", is_global=1)
    other = make_schedule("Other", user_ids=[alex])
    _choose(moved, user_id=alex)
    _choose(moved, group_id=tvs)
    _choose(moved, device_id=tablet)
    _choose(other, user_id=alex)

    signed_in.post("/api/v1/schedules/bulk-access",
                   json={"ids": [moved], "access": {**NOBODY, "group_ids": [tvs]}})

    assert _q("SELECT schedule_id, user_id, group_id, device_id FROM schedule_overrides ORDER BY schedule_id") == [
        (moved, None, tvs, None), (other, alex, None, None)]


def test_a_schedule_made_everyones_keeps_its_choices(signed_in):
    alex = make_user("kid1")
    free = make_schedule("Free time", user_ids=[alex])
    _choose(free, user_id=alex)
    _put(signed_in, free, name="Free time", access=EVERYONE)
    assert _q("SELECT user_id FROM schedule_overrides") == [(alex,)]


def test_null_category_ids_keep_the_categories_and_an_empty_list_clears_them(signed_in):
    social = _category("Social")
    school = make_schedule("School")
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, social))
    _put(signed_in, school, lockout_all=True, category_ids=None)
    assert _q("SELECT category_id FROM schedule_categories") == [(social,)]
    assert _q("SELECT lockout_all FROM schedules") == [(1,)]
    body = {"name": "School", "windows": [SCHOOL_DAYS], "time_zone": "UTC", "access": NOBODY}
    signed_in.put(f"/api/v1/schedules/{school}", json=body)  # category_ids absent: same as null
    assert _q("SELECT category_id FROM schedule_categories") == [(social,)]
    _put(signed_in, school, category_ids=[])
    assert _q("SELECT COUNT(*) FROM schedule_categories") == [(0,)]


def test_update_refusals_change_nothing(signed_in):
    social = _category("Social")
    school = make_schedule("School")
    make_schedule("Bedtime")
    assert _err(_put(signed_in, school, name=""))["code"] == "schedules.name.required"
    error = _err(_put(signed_in, school, name="Bedtime"), 409)
    assert error["code"] == "schedules.name.taken" and error["params"] == {"name": "Bedtime"}
    assert _err(_put(signed_in, school, time_zone="Nowhere"))["code"] == "schedules.time_zone.invalid"
    assert _err(_put(signed_in, school, windows=[]))["code"] == "schedules.windows.none"
    # internal #75: a category deleted since the page loaded -> nothing saved.
    error = _err(_put(signed_in, school, access=EVERYONE, category_ids=[social, 9999]), 409)
    assert error["code"] == "common.stale_selection"
    assert _q("SELECT name, is_global FROM schedules WHERE id = ?", (school,)) == [("School", 0)]
    assert _q("SELECT COUNT(*) FROM schedule_categories") == [(0,)]
    assert _q("SELECT days_of_week FROM schedule_windows WHERE schedule_id = ?", (school,)) == [
        ("mon,tue,wed,thu,fri",)]  # the refused empty window list kept the old windows


def test_a_missing_name_leaves_it_unchanged(signed_in):
    school = make_schedule("School")
    body = {"windows": [SCHOOL_DAYS], "time_zone": "UTC", "access": NOBODY}
    assert signed_in.put(f"/api/v1/schedules/{school}", json=body).status_code == 200
    assert _q("SELECT name FROM schedules") == [("School",)]


# ---- a category over the size limit (filter-list behaviour, any targets) ----

def _huge(monkeypatch, name="Huge"):
    """A category over the size limit (lowered to 1 domain)."""
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 1)
    category_id = _category(name)
    for pattern in (r"a\.example", r"b\.example"):
        _exec("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
              (category_id, pattern, db.now_iso()))
    return category_id


def _link(schedule_id, category_id):
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (schedule_id, category_id))


def test_a_schedule_for_some_people_keeps_a_category_of_any_size(signed_in, monkeypatch):
    huge = _huge(monkeypatch)
    social = _category("Social")
    alex = make_user("kid1")
    school = make_schedule("School")
    assert _put(signed_in, school, name="School days", access={**NOBODY, "user_ids": [alex]},
                category_ids=[huge, social]).status_code == 200
    assert _q("SELECT category_id FROM schedule_categories ORDER BY category_id") == [(huge,), (social,)]
    assert _q("SELECT user_id FROM schedule_users") == [(alex,)]


def test_bulk_access_moves_schedules_with_a_large_category_off_everyone(signed_in, monkeypatch):
    huge = _huge(monkeypatch)
    tvs = make_group("TVs")
    house = make_schedule("House", is_global=1)
    _link(house, huge)
    notice = signed_in.post("/api/v1/schedules/bulk-access",
                            json={"ids": [house], "access": {**NOBODY, "group_ids": [tvs]}}).get_json()["notice"]
    assert (notice["code"], notice["params"], notice["level"]) == ("schedules.bulk_access.done", {"count": 1}, "success")
    assert "followup" not in notice
    assert _q("SELECT schedule_id FROM schedule_groups") == [(house,)]


# ---- copy / delete / bulk / csv ----

def test_copy_names_and_children_but_not_overrides(signed_in):
    alex = make_user("kid1")
    social = _category("Social")
    school = make_schedule("School", user_ids=[alex], is_global=1, lockout_all=1)
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (school, social))
    until = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _exec("INSERT INTO schedule_overrides (schedule_id, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
          (school, alex, until, db.now_iso()))
    names = []
    for _ in range(3):
        body = signed_in.post(f"/api/v1/schedules/{school}/copy", json={}).get_json()
        names.append(body["notice"]["params"]["name"])
    assert names == ["Copy of School", "Copy of School (2)", "Copy of School (3)"]
    copy_id = body["id"]
    assert _q("SELECT is_global, lockout_all FROM schedules WHERE id = ?", (copy_id,)) == [(1, 1)]
    for table, column in (("schedule_windows", "start_time"), ("schedule_categories", "category_id"),
                          ("schedule_users", "user_id")):
        assert _q(f"SELECT {column} FROM {table} WHERE schedule_id = ?", (copy_id,)) == \
            _q(f"SELECT {column} FROM {table} WHERE schedule_id = ?", (school,))
    assert _q("SELECT COUNT(*) FROM schedule_overrides WHERE schedule_id = ?", (copy_id,)) == [(0,)]
    assert _err(signed_in.post("/api/v1/schedules/999/copy", json={}), 404)["code"] == "schedules.not_found"


def test_delete_and_bulk_delete(signed_in):
    a, b, c = make_schedule("A"), make_schedule("B"), make_schedule("C")
    assert signed_in.delete(f"/api/v1/schedules/{a}").get_json()["notice"]["code"] == "schedules.delete.done"
    notice = signed_in.post("/api/v1/schedules/bulk-delete", json={"ids": [b, c]}).get_json()["notice"]
    assert notice["params"] == {"count": 2}
    assert _q("SELECT COUNT(*) FROM schedules") == [(0,)]
    assert _err(signed_in.post("/api/v1/schedules/bulk-delete", json={"ids": []}))["code"] == "common.no_selection"


def test_bulk_access_never_touches_what_they_block(signed_in):
    social = _category("Social")
    tvs = make_group("TVs")
    a = make_schedule("A", lockout_all=1)
    b = make_schedule("B")
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (b, social))
    notice = signed_in.post("/api/v1/schedules/bulk-access",
                            json={"ids": [a, b, 999], "access": {**NOBODY, "group_ids": [tvs]}}).get_json()["notice"]
    assert notice["code"] == "schedules.bulk_access.done" and notice["params"] == {"count": 2}
    assert _q("SELECT schedule_id FROM schedule_groups ORDER BY schedule_id") == [(a,), (b,)]
    assert _q("SELECT id, lockout_all FROM schedules ORDER BY id") == [(a, 1), (b, 0)]
    assert _q("SELECT schedule_id, category_id FROM schedule_categories") == [(b, social)]
    only_unknown = signed_in.post("/api/v1/schedules/bulk-access", json={"ids": [999], "access": EVERYONE})
    assert only_unknown.get_json()["notice"]["level"] == "error"
    assert _err(signed_in.post("/api/v1/schedules/bulk-access", json={"ids": [], "access": EVERYONE}))["code"] == \
        "common.no_selection"


def test_csv(signed_in):
    make_schedule("=Night", windows=(("mon,tue,wed,thu,fri,sat,sun", "21:00", "06:00"), ("sat,sun", "10:00", "10:00")),
                  lockout_all=1, is_fallback=1, is_global=1)
    resp = signed_in.get("/api/v1/schedules/export.csv")
    assert resp.headers["Content-Disposition"] == "attachment; filename=schedules.csv"
    assert resp.get_data(as_text=True).splitlines() == [
        "Name,When,Time zone,Effect,Applies to",
        "'=Night,\"Every day 21:00–06:00; Sat, Sun all day\",UTC,Full lockout (fallback),Everyone",
    ]


def test_schedules_need_a_session(api_client):
    assert api_client.get("/api/v1/schedules").status_code == 401


def test_schedules_need_csrf(api_client, signed_in):
    resp = signed_in.client.post("/api/v1/schedules", json={"name": "X", "windows": [SCHOOL_DAYS]})
    assert resp.status_code == 403
    assert _q("SELECT COUNT(*) FROM schedules") == [(0,)]


def test_the_windows_list_is_bounded(signed_in):
    rows = [SCHOOL_DAYS] * 101
    assert _err(_add(signed_in, windows=rows))["code"] == "validation.too_many"


def test_a_fallback_clears_a_persons_gap(signed_in):
    alex = make_user("kid1", "Alex")
    make_schedule("School", user_ids=[alex])
    gaps = signed_in.get("/api/v1/schedules").get_json()["coverage_gaps"]
    assert [g["label"] for g in gaps] == ["Alex"]
    make_schedule("Default", windows=(("mon,tue,wed,thu,fri,sat,sun", "00:00", "00:00"),), is_fallback=1,
                  user_ids=[alex])
    assert signed_in.get("/api/v1/schedules").get_json()["coverage_gaps"] == []
