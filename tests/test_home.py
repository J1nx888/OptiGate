"""GET /home, GET /search and /meta's `needs_parent` (internal #771): each child
right now, and everything that waits for a parent, in one place."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import db
import yt_policy
from api_factories import make_access_log_row, make_device, make_domain, make_group, make_schedule, make_user
from services.folder_requests import FolderRequests
from services.schedule_reach import Target, TargetNow
from test_app_approvals import CHAT, CHROME, GAME, _decide, _report, person, phone, sender  # noqa: F401 -- fixtures
from test_managed_devices import _with_conn, ca_file, fresh_enrol_limiter, ready  # noqa: F401 -- fixtures

EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"
MONDAY_NOON = datetime(2026, 9, 14, 12, 0, tzinfo=timezone.utc)


def _home(client) -> dict:
    response = client.get("/api/v1/home")
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _needs_parent(client) -> int:
    return client.get("/api/v1/meta").get_json()["needs_parent"]


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _ask_for_time(app) -> int:
    return app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()["id"]


@pytest.fixture
def conn(api_app):
    conn = db.get_conn()
    yield conn
    conn.close()


def test_an_empty_household_has_nothing_waiting(signed_in):
    assert _home(signed_in) == {
        "children": [], "apps": [], "time_requests": [], "site_requests": [], "youtube_requests": [],
        "folder_requests": {}, "new_devices": [], "without_owner": [], "household_paused_at": None,
    }
    assert _needs_parent(signed_in) == 0


@pytest.mark.parametrize("path", ["/api/v1/home", "/api/v1/search?q=a"], ids=["home", "search"])
def test_both_need_a_session(api_client, path):
    assert api_client.get(path).status_code == 401


# ---- apps and time requests ----

def test_waiting_apps_come_with_what_a_decision_needs(phone, signed_in):
    device, app = phone
    _report(app, GAME, CHROME)

    apps = _home(signed_in)["apps"]

    assert [(a["device_id"], a["person"], a["package"], a["label"], a["preloaded"]) for a in apps] == [
        (device, "Alex", "com.example.game", "A Game", False),
        (device, "Alex", "com.android.chrome", "Chrome", True),
    ]
    assert _needs_parent(signed_in) == 2


def test_an_app_on_two_phones_of_one_child_is_one_decision(phone, person, signed_in):
    device, app = phone
    _report(app, GAME)
    other = make_device(mac="aa:bb:cc:dd:ee:77", label="Second phone", user_id=person)

    def add_phone(conn):
        managed = conn.execute(
            "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at) VALUES (?, 'key', '2.0', ?)",
            (other, db.now_iso())).lastrowid
        conn.execute("INSERT INTO managed_device_apps (managed_device_id, package, label, preloaded, pausable, "
                     "first_seen_at, review) VALUES (?, 'com.example.game', 'A Game', 0, 1, ?, 0)",
                     (managed, db.now_iso()))

    _with_conn(add_phone)

    assert len(_home(signed_in)["apps"]) == 1
    assert _needs_parent(signed_in) == 1

    _decide(signed_in, device, ("com.example.game", "approved"))
    assert _home(signed_in)["apps"] == []


def test_apps_only_wait_while_install_approvals_are_on(phone, signed_in):
    device, app = phone
    _report(app, GAME)

    signed_in.put(f"/api/v1/devices/{device}/managed/apps/approvals", json={"on": False})

    assert _home(signed_in)["apps"] == []


def test_an_app_android_cannot_pause_never_waits(phone, signed_in):
    _device, app = phone
    _report(app, {**GAME, "pausable": False})

    assert _home(signed_in)["apps"] == []


def test_a_time_request_waits_until_it_is_answered(phone, person, signed_in, sender):
    device, app = phone
    request = _ask_for_time(app)

    waiting = _home(signed_in)["time_requests"]
    assert [(r["id"], r["device_id"], r["user_id"], r["person"], r["label"]) for r in waiting] == [
        (request, device, person, "Alex", None)]
    assert _needs_parent(signed_in) == 1

    signed_in.post(f"/api/v1/devices/{device}/managed/time-requests/{request}", json={"grant": True, "minutes": 15})

    home = _home(signed_in)
    assert home["time_requests"] == []
    assert home["children"][0]["today"]["extra"] == 15
    assert _needs_parent(signed_in) == 0


@pytest.mark.parametrize("to_a_child", [True, False], ids=["another-child", "nobody"])
def test_a_time_request_goes_away_when_its_phone_is_no_longer_the_childs(phone, person, signed_in, sender, to_a_child):
    device, app = phone
    request = _ask_for_time(app)
    ben = make_user(username="ben", display_name="Ben")

    signed_in.patch(f"/api/v1/devices/{device}", json={"assignment": f"user:{ben}" if to_a_child else ""})

    assert _home(signed_in)["time_requests"] == []
    assert _needs_parent(signed_in) == 0
    answer = signed_in.post(f"/api/v1/devices/{device}/managed/time-requests/{request}", json={"grant": True, "minutes": 15})
    assert answer.status_code == (404 if to_a_child else 409), "no time goes to the phone's new child"

    signed_in.patch(f"/api/v1/devices/{device}", json={"assignment": f"user:{person}"})
    assert [r["person"] for r in _home(signed_in)["time_requests"]] == ["Alex"]


# ---- the children ----

def test_a_child_without_a_managed_phone_has_no_phone_time(signed_in):
    make_user(display_name="Sam")

    assert _home(signed_in)["children"] == [
        {"id": 1, "name": "Sam", "pause": {"by": None, "since": None, "device_count": 0, "paused_count": 0},
         "schedules": [], "phones_screen_time_off": [], "phone_id": None, "today": None}]


def test_a_child_with_a_managed_phone_shows_todays_use(phone, person, signed_in):
    device, _app = phone
    _with_conn(lambda conn: conn.execute(
        "INSERT INTO managed_device_usage (managed_device_id, day, package, minutes) "
        "SELECT id, ?, 'com.example.game', 42 FROM managed_devices WHERE device_id = ?", (_today(), device)))

    child = _home(signed_in)["children"][0]

    assert child["phone_id"] == device
    assert child["today"] == {"date": _today(), "minutes": None, "used": 42, "extra": 0, "not_counting": []}


def test_phone_time_names_each_phone_that_may_not_count_it(phone, person, signed_in):
    device, app = phone

    def report(usage_access: bool) -> None:
        response = app.send("POST", "/usage", {"date": _today(), "usage_access": usage_access, "apps": []})
        assert response.status_code == 200, response.get_json()

    report(False)
    assert _home(signed_in)["children"][0]["today"]["not_counting"] == [{"id": device, "name": "Spare phone"}]

    report(True)
    assert _home(signed_in)["children"][0]["today"]["not_counting"] == []


def test_a_paused_child_says_since_when(signed_in):
    user = make_user()
    make_device(user_id=user)
    signed_in.post(f"/api/v1/users/{user}/pause")

    pause = _home(signed_in)["children"][0]["pause"]
    assert (pause["by"], pause["device_count"], pause["paused_count"]) == ("person", 1, 1) and pause["since"]


def test_a_child_says_when_the_whole_house_or_each_of_their_devices_is_paused(signed_in):
    device = make_device(user_id=make_user())

    signed_in.post(f"/api/v1/devices/{device}/pause", json={})
    assert _home(signed_in)["children"][0]["pause"]["by"] == "device"
    signed_in.post("/api/v1/devices/pause-all", json={})
    assert _home(signed_in)["children"][0]["pause"]["by"] == "house"


def test_what_is_in_effect_for_a_child_and_until_when(conn):
    user = make_user()
    make_schedule("Homework", windows=((EVERY_DAY, "11:00", "18:00"),), user_ids=[user])
    make_schedule("Evening", windows=((EVERY_DAY, "18:00", "20:00"),), user_ids=[user])

    now = TargetNow(conn, Target.person(conn, user), MONDAY_NOON).all()

    assert [(s["name"], s["until"], s["lockout_all"], s["shifted"]) for s in now] == [
        ("Homework", "2026-09-14T18:00:00Z", False, False)]


def test_a_lockout_comes_before_other_schedules(conn):
    user = make_user()
    make_schedule("Always on", windows=((EVERY_DAY, "00:00", "23:59"),), is_global=1)
    make_schedule("Bedtime", windows=((EVERY_DAY, "11:00", "13:00"),), user_ids=[user], lockout_all=1)

    assert [s["name"] for s in TargetNow(conn, Target.person(conn, user), MONDAY_NOON).all()] == ["Bedtime", "Always on"]


def _override(conn, schedule: int, expires_at: str, **target: int) -> None:
    [(column, value)] = target.items()
    conn.execute(f"INSERT INTO schedule_overrides (schedule_id, {column}, expires_at, created_at) VALUES (?, ?, ?, ?)",
                 (schedule, value, expires_at, db.now_iso()))


def _now(conn, user: int) -> list[tuple]:
    """(name, whose device it is on alone, until) of each schedule in effect for a child."""
    return [(s["name"], s["device"] and s["device"]["name"], s["until"])
            for s in TargetNow(conn, Target.person(conn, user), MONDAY_NOON).all()]


def test_a_schedule_for_one_device_names_the_device(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet")
    make_schedule("Tablet rest", windows=((EVERY_DAY, "11:00", "13:00"),), device_ids=[tablet], lockout_all=1)

    assert _now(conn, user) == [("Tablet rest", "Ava's tablet", "2026-09-14T13:00:00Z")]


def test_a_childs_own_schedule_comes_before_one_devices_and_keeps_its_end(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet")
    make_device(mac="aa:bb:cc:dd:ee:02", user_id=user, label="Ava's phone")
    make_schedule("Homework", windows=((EVERY_DAY, "11:00", "14:00"),), user_ids=[user])
    make_schedule("Tablet rest", windows=((EVERY_DAY, "11:00", "13:00"),), device_ids=[tablet], lockout_all=1)

    assert _now(conn, user) == [("Homework", None, "2026-09-14T14:00:00Z"),
                                ("Tablet rest", "Ava's tablet", "2026-09-14T13:00:00Z")]


def test_a_schedule_used_for_now_on_one_device_is_not_the_whole_childs(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet")
    make_device(mac="aa:bb:cc:dd:ee:02", user_id=user, label="Ava's phone")
    make_schedule("Homework", windows=((EVERY_DAY, "11:00", "14:00"),), user_ids=[user])
    bedtime = make_schedule("Bedtime", windows=((EVERY_DAY, "21:00", "23:00"),), is_global=1, lockout_all=1)
    _override(conn, bedtime, "2026-09-14T15:00:00Z", device_id=tablet)

    assert _now(conn, user) == [("Homework", None, "2026-09-14T14:00:00Z"),
                                ("Bedtime", "Ava's tablet", "2026-09-14T15:00:00Z")]


def test_a_childs_schedule_chosen_for_longer_on_one_device_ends_at_its_own_time_for_the_rest(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet")
    make_device(mac="aa:bb:cc:dd:ee:02", user_id=user, label="Ava's phone")
    homework = make_schedule("Homework", windows=((EVERY_DAY, "11:00", "14:00"),), user_ids=[user])
    _override(conn, homework, "2026-09-14T16:00:00Z", device_id=tablet)

    now = TargetNow(conn, Target.person(conn, user), MONDAY_NOON).all()
    assert [(s["until"], s["shifted"], s["device"] and s["device"]["id"]) for s in now] == [
        ("2026-09-14T14:00:00Z", False, None), ("2026-09-14T16:00:00Z", True, tablet)]


def test_a_schedule_used_for_now_on_the_only_device_turns_the_childs_off_there(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet")
    make_schedule("Homework", windows=((EVERY_DAY, "11:00", "14:00"),), user_ids=[user])
    free = make_schedule("Free time", windows=((EVERY_DAY, "18:00", "19:00"),), user_ids=[user])
    _override(conn, free, "2026-09-14T13:00:00Z", device_id=tablet)

    assert _now(conn, user) == [("Free time", "Ava's tablet", "2026-09-14T13:00:00Z")]
    assert TargetNow(conn, Target.person(conn, user), MONDAY_NOON).then() == {"name": "Homework", "lockout_all": False}


def test_what_follows_a_childs_schedule_is_theirs_too_and_not_one_devices(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet")
    make_device(mac="aa:bb:cc:dd:ee:02", user_id=user, label="Ava's phone")
    make_schedule("Homework", windows=((EVERY_DAY, "11:00", "14:00"),), user_ids=[user])
    make_schedule("Tablet rest", windows=((EVERY_DAY, "11:00", "18:00"),), device_ids=[tablet], lockout_all=1)

    assert TargetNow(conn, Target.person(conn, user), MONDAY_NOON).then() is None


def test_a_schedule_on_a_device_that_is_not_filtered_is_not_said_to_be_on(conn):
    user = make_user()
    tablet = make_device(user_id=user, label="Ava's tablet", ignored=1)
    make_schedule("Tablet rest", windows=((EVERY_DAY, "11:00", "13:00"),), device_ids=[tablet])

    assert _now(conn, user) == []


def test_a_devices_own_page_shows_its_schedule_without_naming_it(conn):
    tablet = make_device(user_id=make_user(), label="Ava's tablet")
    make_schedule("Tablet rest", windows=((EVERY_DAY, "11:00", "13:00"),), device_ids=[tablet])
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (tablet,)).fetchone()

    [now] = TargetNow(conn, Target.device(conn, row), MONDAY_NOON).all()
    assert (now["name"], now["device"]) == ("Tablet rest", None)


# ---- sites, videos, devices ----

def test_a_site_request_is_the_logs_own_row(signed_in):
    user = make_user()
    device = make_device(user_id=user, label="Laptop")
    asked = make_access_log_row("games.example.com", user_id=user, device_id=device, approval_requested_at=db.now_iso())
    make_access_log_row("other.example.com", user_id=user, device_id=device)

    waiting = _home(signed_in)["site_requests"]

    assert [r["domain"] for r in waiting] == ["games.example.com"]
    assert (waiting[0]["id"], waiting[0]["person"], waiting[0]["approvable"]) == (asked, "Alex", True)
    assert _needs_parent(signed_in) == 1


def _youtube_request(status: str = "pending") -> None:
    _with_conn(lambda conn: conn.execute(
        "INSERT INTO yt_requests (user_id, kind, target_id, title, status, created_at) "
        "VALUES (?, 'video', 'dQw4w9WgXcQ', 'A video', ?, ?)", (make_user(), status, db.now_iso())))


def test_a_video_request_waits_only_while_youtube_is_on(signed_in):
    _youtube_request()
    assert _home(signed_in)["youtube_requests"] == []

    _with_conn(lambda conn: db.set_setting(conn, yt_policy.ENABLED_SETTING, "1"))

    assert [r["title"] for r in _home(signed_in)["youtube_requests"]] == ["A video"]
    assert _needs_parent(signed_in) == 1


def test_an_answered_video_request_is_left_out(signed_in):
    _youtube_request("declined")
    _with_conn(lambda conn: db.set_setting(conn, yt_policy.ENABLED_SETTING, "1"))

    assert _home(signed_in)["youtube_requests"] == []


def test_a_folder_whose_requests_are_report_rows_is_not_counted_twice(conn, monkeypatch):
    class Folder:
        @staticmethod
        def pending_requests(_conn) -> int:
            return 2

    parts = {"webapi": [("kept", Folder), ("reported", Folder), ("silent", object)], "report_approve": [("reported", object)]}
    monkeypatch.setattr("integration_folders.FOLDERS.modules", parts.__getitem__, raising=False)

    assert FolderRequests(conn).counts() == {"kept": 2, "reported": 2}
    assert FolderRequests(conn).beyond_report() == {"kept": 2}


def test_a_new_device_waits_until_dismissed(signed_in):
    device = make_device(is_authenticated=0)

    assert [d["id"] for d in _home(signed_in)["new_devices"]] == [device]
    assert _needs_parent(signed_in) == 1

    signed_in.post(f"/api/v1/devices/{device}/dismiss-pending")

    assert _home(signed_in)["new_devices"] == []
    assert _needs_parent(signed_in) == 0


def test_a_device_whose_child_was_deleted_waits_for_an_owner(signed_in):
    child = make_user("ben")
    device = make_device(label="Tablet", user_id=child)
    signed_in.post(f"/api/v1/devices/{device}/pause")
    signed_in.delete(f"/api/v1/users/{child}")

    (left,) = _home(signed_in)["without_owner"]
    assert (left["id"], left["pause"]["by"]) == (device, "device")
    assert [d["id"] for d in signed_in.get("/api/v1/devices").get_json()["without_owner"]] == [device]
    assert _needs_parent(signed_in) == 1

    signed_in.patch(f"/api/v1/devices/{device}", json={"assignment": ""})

    assert _home(signed_in)["without_owner"] == []
    assert _needs_parent(signed_in) == 0


def test_one_that_waits_for_a_login_is_only_among_the_new_devices(signed_in):
    group = make_group("TVs", bypass_login=1)
    device = make_device(group_id=group, is_authenticated=0)
    signed_in.delete(f"/api/v1/groups/{group}")

    home = _home(signed_in)
    assert ([d["id"] for d in home["new_devices"]], home["without_owner"]) == ([device], [])


# ---- search ----

def _found(client, text: str) -> list[tuple]:
    response = client.get("/api/v1/search", query_string={"q": text})
    return [(item["kind"], item["label"], item["detail"]) for item in response.get_json()["items"]]


def test_search_finds_each_kind_by_name(phone, person, signed_in):
    _device, app = phone
    _report(app, GAME)
    make_domain(r"games\.example\.com")
    make_schedule("Game night")

    assert _found(signed_in, "GAME") == [
        ("app", "A Game", "Spare phone"), ("site", "games.example.com", None), ("schedule", "Game night", None)]
    assert _found(signed_in, "ale") == [("person", "Alex", None)]
    assert _found(signed_in, "spare") == [("device", "Spare phone", "Alex")]


def test_search_takes_wildcards_as_plain_text(signed_in):
    make_user(display_name="Sam")

    assert _found(signed_in, "%") == []
    assert _found(signed_in, "  ") == []


def test_search_lists_a_few_of_each_kind(signed_in):
    for number in range(9):
        make_user(username=f"kid{number}", display_name=f"Kid {number}")

    assert len(_found(signed_in, "kid")) == 6
