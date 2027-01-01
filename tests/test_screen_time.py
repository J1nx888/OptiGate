"""Phase 2 of protection away from home, slice 4's box side (internal #214,
the internal design notes, "Bedtime and downtime"): each
managed phone's plan of bedtime and downtime periods, a schedule's
downtime apps, a person's bedtime apps, and backups."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

import schedule_eval
from services import schedules
from services.screen_time import PhonePlan, PlanInputs
from test_app_approvals import CHAT, GAME, _report, person, phone, sender  # noqa: F401 -- fixtures
from test_managed_devices import (  # noqa: F401 -- fixtures
    _backup_and_restore, _with_conn, ca_file, fresh_enrol_limiter, ready,
)

# A Tuesday noon, UTC.
NOW = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)

EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"

GAME_PACKAGE = "com.example.game"


def _schedule(name: str, start: str, end: str, *, lockout: bool, user_id: int | None = None) -> int:
    """A schedule in UTC for one person (or nobody), straight into the database."""
    def work(conn):
        schedule_id = conn.execute(
            "INSERT INTO schedules (name, time_zone, lockout_all, created_at) VALUES (?, 'UTC', ?, '2026-11-01T00:00:00Z')",
            (name, int(lockout)),
        ).lastrowid
        conn.execute(
            "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
            (schedule_id, EVERY_DAY, start, end),
        )
        if user_id is not None:
            conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule_id, user_id))
        conn.commit()
        return schedule_id

    return _with_conn(work)


def _downtime_apps(schedule_id: int, *packages: str) -> None:
    def work(conn):
        conn.executemany(
            "INSERT INTO schedule_apps (schedule_id, package, label) VALUES (?, ?, ?)",
            [(schedule_id, p, p) for p in packages],
        )
        conn.commit()

    _with_conn(work)


def _only(schedule_id: int, *packages: str) -> None:
    """Makes `schedule_id` an "only these apps" schedule with `packages` (internal #718)."""
    _downtime_apps(schedule_id, *packages)
    _with_conn(lambda conn: (conn.execute("UPDATE schedules SET app_mode = 'only' WHERE id = ?", (schedule_id,)),
                             conn.commit()))


def _plan(device: int, now: datetime = NOW) -> list[dict]:
    return _with_conn(lambda conn: PhonePlan(conn, device, now).periods())


# ---- the plan ----

def test_a_phone_with_no_schedules_has_an_empty_plan(phone):
    device, app = phone

    answer = app.send("GET", "/time").get_json()

    assert answer["periods"] == [] and answer["bedtime_apps"] == []
    assert answer["version"] == app.send("GET", "/policy").get_json()["time"]


def test_bedtime_comes_from_a_full_lockout_schedule(phone, person):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)

    periods = _plan(device)

    assert periods[0] == {"start": "2026-11-10T21:00:00Z", "end": "2026-11-11T07:00:00Z", "bedtime": True, "apps": []}
    assert len(periods) == 15  # tonight and the next fourteen nights, cut at the horizon
    assert all(p["bedtime"] for p in periods)


def test_a_period_already_running_keeps_its_real_start(phone, person):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)

    periods = _plan(device, datetime(2026, 11, 10, 23, 0, tzinfo=timezone.utc))

    assert periods[0]["start"] == "2026-11-10T21:00:00Z"


def test_downtime_pauses_the_schedules_apps(phone, person):
    device, _app = phone
    homework = _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)
    _downtime_apps(homework, "com.example.game", "com.example.chat")

    first = _plan(device)[0]

    assert first == {"start": "2026-11-10T16:00:00Z", "end": "2026-11-10T18:00:00Z", "bedtime": False,
                     "apps": ["com.example.chat", "com.example.game"]}


def test_a_schedule_without_apps_isnt_downtime(phone, person):
    device, _app = phone
    _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)

    assert _plan(device) == []


def test_bedtime_wins_over_downtime(phone, person):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)
    evening = _schedule("Evening", "20:00", "22:00", lockout=False, user_id=person)
    _downtime_apps(evening, "com.example.game")

    first, second = _plan(device)[:2]

    assert (first["start"], first["end"], first["apps"]) == ("2026-11-10T20:00:00Z", "2026-11-10T21:00:00Z", ["com.example.game"])
    assert (second["start"], second["bedtime"], second["apps"]) == ("2026-11-10T21:00:00Z", True, [])


def test_a_schedule_for_someone_else_doesnt_reach_the_phone(phone):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True)

    assert _plan(device) == []


def test_an_override_lifts_bedtime_until_it_ends(phone, person):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)
    free = _schedule("Free time", "00:00", "00:00", lockout=False, user_id=person)

    def override(conn):
        conn.execute(
            "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) "
            "VALUES (?, ?, '2026-11-10T11:00:00Z', '2026-11-10T22:30:00Z')",
            (free, person),
        )
        conn.commit()

    _with_conn(override)

    assert _plan(device)[0]["start"] == "2026-11-10T22:30:00Z"


def test_the_plan_changes_its_version_when_a_parent_changes_it(phone, person):
    device, app = phone
    homework = _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)
    before = app.send("GET", "/policy").get_json()["time"]

    _downtime_apps(homework, "com.example.game")

    assert app.send("GET", "/policy").get_json()["time"] != before


# ---- the kept plan (internal #463) ----

def _reads(conn, action) -> list[str]:
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        action()
    finally:
        conn.set_trace_callback(None)
    return statements


@pytest.fixture
def fresh_plans(monkeypatch):
    monkeypatch.setattr(PhonePlan, "_kept", {})


def test_a_check_in_with_nothing_changed_keeps_the_plan(phone, person, fresh_plans):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)

    def work(conn):
        first = PhonePlan(conn, device, NOW).version()
        reads = _reads(conn, lambda: PhonePlan(conn, device, NOW + timedelta(minutes=5)).version())
        return first, reads

    first, reads = _with_conn(work)

    assert first and not any("schedule_windows WHERE" in sql for sql in reads)
    assert len(reads) < 20


def test_a_kept_plan_gives_way_when_a_parent_changes_something(phone, person, fresh_plans):
    device, _app = phone
    bedtime = _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)
    before = _with_conn(lambda conn: PhonePlan(conn, device, NOW).answer())

    def later_bedtime(conn):
        conn.execute("UPDATE schedule_windows SET start_time = '22:00' WHERE schedule_id = ?", (bedtime,))
        conn.commit()

    _with_conn(later_bedtime)
    after = _with_conn(lambda conn: PhonePlan(conn, device, NOW).answer())

    assert after["version"] != before["version"]
    assert after["periods"][0]["start"] == "2026-11-10T22:00:00Z"


def test_a_kept_plan_gives_way_when_a_period_ends(phone, person, fresh_plans):
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)
    tonight = _with_conn(lambda conn: PhonePlan(conn, device, NOW).answer())
    ends = tonight["periods"][0]["end"]

    morning = _with_conn(lambda conn: PhonePlan(conn, device, datetime(2026, 11, 11, 7, 1, tzinfo=timezone.utc)).answer())

    assert morning["version"] != tonight["version"]
    assert all(period["end"] != ends for period in morning["periods"])


def test_the_stamp_covers_every_table_the_plan_reads(phone, person, fresh_plans):
    """A table the plan reads that the stamp left out would keep a stale
    plan after a parent changed it: holidays, a fallback, an override and
    screen time off on the phone all take the plan down their own paths."""
    device, _app = phone
    _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)
    free = _schedule("Free time", "08:00", "20:00", lockout=False, user_id=person)

    def everything(conn):
        conn.execute("UPDATE schedules SET is_fallback = 1 WHERE id = ?", (free,))
        holiday = conn.execute(
            "INSERT INTO holidays (name, day_type, created_at) VALUES ('Break', 'sun', '2026-11-01T00:00:00Z')"
        ).lastrowid
        conn.execute(
            "INSERT INTO holiday_dates (holiday_id, start_date, end_date, created_at) "
            "VALUES (?, '2026-11-12', '2026-11-13', '2026-11-01T00:00:00Z')", (holiday,),
        )
        conn.execute(
            "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) "
            "VALUES (?, ?, '2026-11-10T11:00:00Z', '2026-11-10T13:00:00Z')", (free, person),
        )
        conn.execute("UPDATE managed_devices SET screen_time_off_until = '2026-11-10T23:00:00Z' WHERE device_id = ?",
                     (device,))
        conn.commit()

        read = set()
        for sql in _reads(conn, lambda: PhonePlan(conn, device, NOW).answer()):
            read |= set(re.findall(r"(?:FROM|JOIN)\s+\"?(\w+)", sql, re.IGNORECASE))
        stamped = {row[0] for row in conn.execute(PlanInputs._TABLES)} | {
            "devices", "managed_devices", "managed_device_apps", "sqlite_master",
        }
        return read, stamped

    read, stamped = _with_conn(everything)

    assert {"holidays", "holiday_dates", "schedule_overrides"} <= read
    assert read <= stamped


# ---- a schedule's downtime apps ----

def test_a_parent_picks_downtime_apps_from_the_managed_phones(phone, person, signed_in):
    device, app = phone
    _report(app, GAME, CHAT)
    homework = _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)

    offered = signed_in.get(f"/api/v1/schedules/{homework}").get_json()["phone_apps"]
    response = signed_in.put(f"/api/v1/schedules/{homework}/apps", json={"packages": ["com.example.game"]})

    assert [a["package"] for a in offered["known"]] == ["com.example.game", "com.example.chat"]
    assert len(offered["known"][0]["devices"]) == 1  # the phones that have it, to tell two of one name apart
    assert response.status_code == 200, response.get_json()
    saved = signed_in.get(f"/api/v1/schedules/{homework}").get_json()["phone_apps"]["apps"]
    assert saved == [{"package": "com.example.game", "label": "A Game"}]


def test_downtime_apps_must_be_on_a_managed_phone(phone, person, signed_in):
    homework = _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)

    response = signed_in.put(f"/api/v1/schedules/{homework}/apps", json={"packages": ["com.example.game"]})

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "screen_time.unknown_app"


def test_a_full_lockout_takes_no_downtime_apps(phone, person, signed_in):
    _device, app = phone
    _report(app, GAME)
    bedtime = _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)

    response = signed_in.put(f"/api/v1/schedules/{bedtime}/apps", json={"packages": ["com.example.game"]})

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "screen_time.lockout_pauses_all"


# ---- "only these apps" (internal #718) ----

def test_only_these_apps_names_the_ones_that_work(phone, person):
    device, app = phone
    _report(app, GAME, CHAT)
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school, "com.example.game")

    first = _plan(device)[1]

    # The others are listed to pause as well, for an app from before #718 that reads only "apps".
    assert first == {"start": "2026-11-11T08:00:00Z", "end": "2026-11-11T15:00:00Z", "bedtime": False,
                     "apps": ["com.example.chat"], "only": ["com.example.game"]}


def test_only_these_apps_with_none_leaves_calls_alone(phone, person):
    device, _app = phone
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school)

    first = _plan(device)[1]

    assert (first["start"], first["only"], first["apps"]) == ("2026-11-11T08:00:00Z", [], [])


def test_two_only_lists_leave_the_apps_on_both_and_a_pause_list_adds_to_them(phone, person):
    device, _app = phone
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school, "com.example.game", "com.example.maths")
    lesson = _schedule("Lesson", "10:00", "11:00", lockout=False, user_id=person)
    _only(lesson, "com.example.maths", "com.example.reader")
    quiet = _schedule("Quiet", "10:00", "11:00", lockout=False, user_id=person)
    _downtime_apps(quiet, "com.example.maths")

    lesson_time = next(p for p in _plan(device) if p["start"] == "2026-11-11T10:00:00Z")

    assert lesson_time["only"] == ["com.example.maths"]
    assert lesson_time["apps"] == ["com.example.maths"]


def test_bedtime_wins_over_only_these_apps(phone, person):
    device, _app = phone
    _schedule("Bedtime", "14:00", "16:00", lockout=True, user_id=person)
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school, "com.example.game")

    bedtime = next(p for p in _plan(device) if p["start"] == "2026-11-11T14:00:00Z")

    assert bedtime == {"start": "2026-11-11T14:00:00Z", "end": "2026-11-11T16:00:00Z", "bedtime": True, "apps": []}


def test_a_new_report_changes_an_only_plans_version(phone, person, fresh_plans):
    device, app = phone
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school, "com.example.game")
    before = _with_conn(lambda conn: PhonePlan(conn, device, NOW).answer())["version"]

    _report(app, GAME, CHAT)

    after = _with_conn(lambda conn: PhonePlan(conn, device, NOW).answer())["version"]
    assert after != before


def test_a_parent_makes_a_schedule_only_these_apps(phone, person, signed_in):
    _device, app = phone
    _report(app, GAME, CHAT)
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)

    response = signed_in.put(f"/api/v1/schedules/{school}/apps", json={"packages": [GAME_PACKAGE], "mode": "only"})
    kept = signed_in.put(f"/api/v1/schedules/{school}/apps", json={"packages": []})

    assert response.get_json()["notice"]["code"] == "screen_time.schedule_saved_only"
    assert kept.status_code == 200, kept.get_json()
    assert signed_in.get(f"/api/v1/schedules/{school}").get_json()["phone_apps"]["mode"] == "only"


def test_only_these_apps_takes_a_known_mode(phone, person, signed_in):
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)

    response = signed_in.put(f"/api/v1/schedules/{school}/apps", json={"packages": [], "mode": "some"})

    assert response.status_code == 400


def test_a_full_lockout_isnt_only_these_apps(phone, person, signed_in):
    bedtime = _schedule("Bedtime", "21:00", "07:00", lockout=True, user_id=person)

    response = signed_in.put(f"/api/v1/schedules/{bedtime}/apps", json={"packages": [], "mode": "only"})

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "screen_time.lockout_pauses_all"


def test_a_full_lockout_left_at_only_still_clears_its_apps(phone, person, signed_in):
    school = _schedule("School", "08:00", "15:00", lockout=True, user_id=person)
    _only(school)

    response = signed_in.put(f"/api/v1/schedules/{school}/apps", json={"packages": []})

    assert response.status_code == 200, response.get_json()
    assert _with_conn(lambda conn: conn.execute("SELECT app_mode FROM schedules WHERE id = ?", (school,)).fetchone()[0]) == "pause"


def test_turning_screen_time_off_on_the_phone_lifts_an_only_schedule_with_none(phone, person):
    device, _app = phone
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school)

    def lifted(conn):
        conn.execute("UPDATE managed_devices SET screen_time_off_until = '2026-11-10T23:00:00Z' WHERE device_id = ?",
                     (device,))
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (school,)).fetchone()
        return schedule_eval.lifted_on_phone(conn, row, NOW, device)

    assert _with_conn(lifted)


def test_a_copy_keeps_the_apps_and_what_they_mean(phone, person):
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school, "com.example.game")

    def copy(conn):
        _notice, new_id = schedules.copy_schedule(conn, school)
        mode = conn.execute("SELECT app_mode FROM schedules WHERE id = ?", (new_id,)).fetchone()[0]
        apps = [r[0] for r in conn.execute("SELECT package FROM schedule_apps WHERE schedule_id = ?", (new_id,))]
        return mode, apps

    assert _with_conn(copy) == ("only", ["com.example.game"])


# ---- a person's bedtime apps ----

def test_bedtime_apps_reach_the_phone(phone, signed_in):
    device, app = phone
    _report(app, GAME, CHAT)

    response = signed_in.put(f"/api/v1/devices/{device}/managed/bedtime-apps", json={"packages": ["com.example.chat"]})

    assert response.status_code == 200, response.get_json()
    assert app.send("GET", "/time").get_json()["bedtime_apps"] == ["com.example.chat"]
    bedtime = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["bedtime"]
    assert bedtime["apps"] == [{"package": "com.example.chat", "label": "Chat"}]
    assert {a["package"] for a in bedtime["known"]} == {"com.example.game", "com.example.chat"}


def test_bedtime_apps_need_a_person(ready, api_client, signed_in):
    from test_managed_devices import Phone, _token

    app = Phone(api_client)
    assert app.enrol(_token(ready)).status_code == 201

    response = signed_in.put(f"/api/v1/devices/{ready}/managed/bedtime-apps", json={"packages": []})

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "screen_time.no_person"


# ---- backups ----

def test_backups_carry_downtime_and_bedtime_apps(phone, person, signed_in):
    device, app = phone
    _report(app, GAME, CHAT)
    homework = _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)
    assert signed_in.put(f"/api/v1/schedules/{homework}/apps", json={"packages": ["com.example.game"]}).status_code == 200
    assert signed_in.put(f"/api/v1/devices/{device}/managed/bedtime-apps",
                         json={"packages": ["com.example.chat"]}).status_code == 200

    data = _backup_and_restore()

    assert [r["package"] for r in data["schedule_apps"]] == ["com.example.game"]
    assert [r["package"] for r in data["bedtime_apps"]] == ["com.example.chat"]
    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM schedule_apps").fetchone()[0]) == 1
    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM bedtime_apps").fetchone()[0]) == 1


def test_an_older_backup_keeps_this_boxs_screen_time(phone, person, signed_in):
    device, app = phone
    _report(app, GAME, CHAT)
    homework = _schedule("Homework", "16:00", "18:00", lockout=False, user_id=person)
    assert signed_in.put(f"/api/v1/schedules/{homework}/apps", json={"packages": ["com.example.game"]}).status_code == 200
    assert signed_in.put(f"/api/v1/devices/{device}/managed/bedtime-apps",
                         json={"packages": ["com.example.chat"]}).status_code == 200

    def as_format_16(data):
        data["format_version"] = 16
        del data["schedule_apps"]
        del data["bedtime_apps"]
        for schedule in data["schedules"]:
            schedule["id"] += 100  # the backup's id for the same schedule differs
        for table in ("schedule_windows", "schedule_users", "schedule_groups", "schedule_devices",
                      "schedule_categories"):
            for row in data[table]:
                row["schedule_id"] += 100

    _backup_and_restore(as_format_16)

    rows = _with_conn(lambda conn: conn.execute(
        "SELECT s.name, a.package FROM schedule_apps a JOIN schedules s ON s.id = a.schedule_id").fetchall())
    assert [(r["name"], r["package"]) for r in rows] == [("Homework", "com.example.game")]
    bedtime = _with_conn(lambda conn: conn.execute("SELECT package FROM bedtime_apps").fetchall())
    assert [r["package"] for r in bedtime] == ["com.example.chat"]


def test_an_older_backup_keeps_what_a_kept_list_means(phone, person, signed_in):
    _device, app = phone
    _report(app, GAME, CHAT)
    school = _schedule("School", "08:00", "15:00", lockout=False, user_id=person)
    _only(school, GAME_PACKAGE)

    def as_format_16(data):
        data["format_version"] = 16
        del data["schedule_apps"]
        del data["bedtime_apps"]
        for schedule in data["schedules"]:
            del schedule["app_mode"]

    _backup_and_restore(as_format_16)

    row = _with_conn(lambda conn: conn.execute(
        "SELECT s.app_mode, a.package FROM schedule_apps a JOIN schedules s ON s.id = a.schedule_id").fetchone())
    assert tuple(row) == ("only", GAME_PACKAGE)
