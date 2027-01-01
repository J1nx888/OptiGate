"""Phase 2 of protection away from home, slice 5's box side (internal #214,
the internal design notes, "Daily and per-app limits"): each
person's daily and per-app limits, what the phones report, extra time,
a child's requests and the parents' alert, and backups."""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone

import db
from holiday_calendar import NO_HOLIDAYS
from services.screen_limits import DailyLimits, ExtraTime, PhoneLimits, TimeRequests
from test_app_approvals import CHAT, GAME, _report, person, phone, sender  # noqa: F401 -- fixtures
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _backup_and_restore, _token, _with_conn, ca_file, fresh_enrol_limiter, ready,
)

# Monday first, as the device page sends them: two hours on school days, four at the weekend.
WEEK = [120, 120, 120, 120, 120, 240, 240]


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _set(client, device, days=WEEK, apps=()):
    body = {"days": [{"minutes": m} for m in days], "apps": [{"package": p, "minutes": m} for p, m in apps]}
    return client.patch(f"/api/v1/devices/{device}/managed/limits", json=body)


def _usage(app, apps, day=None, access=True):
    body = {"date": day or _today(), "usage_access": access,
            "apps": [{"package": p, "minutes": m} for p, m in apps.items()]}
    response = app.send("POST", "/usage", body)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _limits(client, device):
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["limits"]


def _second_phone(api_client, person):
    """Another managed phone of Alex's."""
    from api_factories import make_device

    device = make_device(mac="aa:bb:cc:00:00:02", label="Second phone", user_id=person)
    second = Phone(api_client)
    assert second.enrol(_token(device)).status_code == 201
    return device, second


# ---- what a phone is told ----

def test_a_phone_is_told_its_limits_for_two_weeks(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _set(signed_in, device, apps=[("com.example.game", 30)]).status_code == 200

    answer = app.send("GET", "/limits").get_json()

    assert answer["time_zone"] == "UTC"
    assert len(answer["days"]) == 16  # yesterday, today and fourteen more
    today = date.fromisoformat(_today())
    assert answer["days"][1] == {"date": today.isoformat(), "minutes": WEEK[today.weekday()]}
    assert answer["apps"] == [{"package": "com.example.game", "minutes": 30}]
    assert answer["version"] == app.send("GET", "/policy").get_json()["limits"]


def test_no_limit_set_means_none(phone):
    _device, app = phone

    answer = app.send("GET", "/limits").get_json()

    assert all(day["minutes"] is None for day in answer["days"]) and answer["apps"] == []


def test_the_version_changes_when_a_parent_changes_a_limit(phone, signed_in):
    device, app = phone
    before = app.send("GET", "/policy").get_json()["limits"]

    assert _set(signed_in, device).status_code == 200

    assert app.send("GET", "/policy").get_json()["limits"] != before


def test_a_holiday_counts_as_the_day_it_is_set_to(phone, person):
    device, _app = phone
    _with_conn(lambda conn: DailyLimits(conn, person).replace(WEEK))

    class Saturdays:
        """Every day is a holiday that counts as a Saturday."""

        @staticmethod
        def weekday(_day):
            return 5

    monday = date(2026, 11, 9)
    minutes = _with_conn(lambda conn: (
        DailyLimits(conn, person).on(monday, NO_HOLIDAYS), DailyLimits(conn, person).on(monday, Saturdays())))

    assert minutes == (120, 240)


def test_the_days_follow_the_household_time_zone(phone, person):
    device, _app = phone

    def answer(conn):
        conn.execute("INSERT INTO settings (key, value) VALUES ('household_time_zone', 'America/New_York')")
        late = datetime(2026, 11, 10, 3, 0, tzinfo=timezone.utc)  # still the 9th in New York
        return PhoneLimits(conn, device, late).answer()

    limits = _with_conn(answer)

    assert limits["time_zone"] == "America/New_York"
    assert limits["days"][1]["date"] == "2026-11-09"


# ---- usage from more than one phone ----

def test_each_phone_hears_what_the_others_used(phone, person, api_client):
    _device, app = phone
    _second, other = _second_phone(api_client, person)

    _usage(other, {"com.example.game": 25, "com.example.chat": 10})
    answer = _usage(app, {"com.example.game": 5})

    assert answer["others"] == {"total": 35, "apps": {"com.example.game": 25, "com.example.chat": 10}}
    assert answer["extra"] == {"total": 0, "apps": {}}


def test_a_report_replaces_the_days_minutes_and_records_usage_access(phone, person, signed_in, api_client):
    device, app = phone
    _second, other = _second_phone(api_client, person)
    _usage(app, {"com.example.game": 5})

    _usage(app, {"com.example.game": 9}, access=False)

    assert _usage(other, {})["others"]["total"] == 9
    assert _limits(signed_in, device)["usage_access"] is False


def test_a_report_for_another_day_is_refused(phone):
    _device, app = phone
    old = (date.fromisoformat(_today()) - timedelta(days=2)).isoformat()

    response = app.send("POST", "/usage", {"date": old, "usage_access": True, "apps": []})

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "limits.bad_day"


def test_yesterdays_last_minutes_are_still_taken(phone):
    _device, app = phone
    yesterday = (date.fromisoformat(_today()) - timedelta(days=1)).isoformat()

    assert _usage(app, {"com.example.game": 3}, day=yesterday)["date"] == yesterday


# ---- the device page ----

def test_the_device_page_shows_limits_and_todays_use(phone, signed_in):
    device, app = phone
    _report(app, GAME, CHAT)
    assert _set(signed_in, device, apps=[("com.example.game", 30)]).status_code == 200
    _usage(app, {"com.example.game": 12, "com.example.chat": 4})

    limits = _limits(signed_in, device)

    assert limits["days"] == WEEK
    assert limits["apps"] == [{"package": "com.example.game", "label": "A Game", "minutes": 30, "used": 12, "extra": 0}]
    assert limits["today"]["used"] == 16
    assert limits["usage_access"] is True
    assert {a["package"] for a in limits["known"]} == {"com.example.game", "com.example.chat"}


def test_the_device_page_shows_todays_use_of_every_app(phone, person, signed_in, api_client):
    device, app = phone
    _report(app, GAME, CHAT)
    _usage(app, {"com.example.game": 12})
    _other, second = _second_phone(api_client, person)
    _usage(second, {"com.example.game": 5})

    known = {a["package"]: a["used"] for a in _limits(signed_in, device)["known"]}

    assert known == {"com.example.game": 17, "com.example.chat": 0}


def test_an_app_limit_must_be_for_an_app_on_the_phone(phone, signed_in):
    device, _app = phone

    response = _set(signed_in, device, apps=[("com.example.game", 30)])

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "screen_time.unknown_app"


def test_a_change_keeps_the_days_and_the_other_apps(phone, signed_in):
    """internal #771: saving one app from an old page took another parent's limit away."""
    device, app = phone
    _report(app, GAME, CHAT)
    assert _set(signed_in, device, apps=[("com.example.game", 30)]).status_code == 200
    path = f"/api/v1/devices/{device}/managed/limits"

    assert signed_in.patch(path, json={"apps": [{"package": "com.example.chat", "minutes": 10}]}).status_code == 200
    limits = _limits(signed_in, device)
    assert limits["days"] == WEEK
    assert {a["package"]: a["minutes"] for a in limits["apps"]} == {"com.example.game": 30, "com.example.chat": 10}

    assert signed_in.patch(path, json={"apps": [{"package": "com.example.game", "minutes": None}]}).status_code == 200
    assert signed_in.patch(path, json={"days": [{"minutes": None}] * 7}).status_code == 200
    limits = _limits(signed_in, device)
    assert limits["days"] == [None] * 7
    assert [a["package"] for a in limits["apps"]] == ["com.example.chat"]


def test_an_app_without_minutes_is_refused_not_unlimited(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _set(signed_in, device, apps=[("com.example.game", 30)]).status_code == 200

    response = signed_in.patch(f"/api/v1/devices/{device}/managed/limits",
                               json={"apps": [{"package": "com.example.game"}]})

    assert response.status_code == 400
    assert [a["minutes"] for a in _limits(signed_in, device)["apps"]] == [30]


def test_limits_need_seven_days(phone, signed_in):
    device, _app = phone

    response = _set(signed_in, device, days=[60, 60])

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "limits.bad_days"


def test_limits_need_a_person(ready, api_client, signed_in):
    app = Phone(api_client)
    assert app.enrol(_token(ready)).status_code == 201

    response = _set(signed_in, ready)

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "limits.no_person"


# ---- extra time and requests ----

def test_a_parent_adds_time_unasked(phone, signed_in):
    device, app = phone
    _report(app, GAME)

    whole = signed_in.post(f"/api/v1/devices/{device}/managed/extra-time", json={"minutes": 30})
    one_app = signed_in.post(f"/api/v1/devices/{device}/managed/extra-time",
                             json={"package": "com.example.game", "minutes": 15})

    assert whole.status_code == 200 and one_app.status_code == 200, (whole.get_json(), one_app.get_json())
    assert _usage(app, {})["extra"] == {"total": 30, "apps": {"com.example.game": 15}}


def test_extra_time_is_any_whole_number_of_minutes_up_to_a_day(phone, signed_in):
    device, app = phone
    url = f"/api/v1/devices/{device}/managed/extra-time"

    custom = signed_in.post(url, json={"minutes": 45})
    too_few = signed_in.post(url, json={"minutes": 0})
    too_many = signed_in.post(url, json={"minutes": 24 * 60 + 1})

    assert custom.status_code == 200, custom.get_json()
    assert custom.get_json()["notice"]["code"] == "limits.time_added"
    assert too_few.status_code == 400 and too_many.status_code == 400
    assert _usage(app, {})["extra"]["total"] == 45


def test_a_whole_day_is_no_limit_for_the_rest_of_today(phone, signed_in):
    device, app = phone
    url = f"/api/v1/devices/{device}/managed/extra-time"

    signed_in.post(url, json={"minutes": 30})
    unlimited = signed_in.post(url, json={"minutes": 24 * 60})

    assert unlimited.get_json()["notice"]["code"] == "limits.unlimited_today"
    # Never more than a day, however it adds up.
    assert _usage(app, {})["extra"]["total"] == 24 * 60
    assert _limits(signed_in, device)["today"]["extra"] == 24 * 60


def test_a_child_asks_and_the_parents_hear_once(phone, sender):
    device, app = phone
    _report(app, GAME)

    first = app.send("POST", "/time-requests", {"date": _today(), "package": "com.example.game"})
    again = app.send("POST", "/time-requests", {"date": _today(), "package": "com.example.game"})

    assert first.status_code == 201, first.get_json()
    assert again.get_json()["id"] == first.get_json()["id"]
    assert len(sender.sent) == 1
    message, click = sender.sent[0]
    assert "Alex asks for more time on A Game" in message
    assert click.endswith(f"/app/devices/{device}#screen-time")


class _AsksAgainFirst:
    """A connection on which a second ask comes in between the first one's check and its save."""

    def __init__(self, conn, ask_again) -> None:
        self._conn = conn
        self._ask_again = ask_again
        self.second = None

    def execute(self, sql, *params):
        if sql.startswith("INSERT INTO time_requests"):
            self.second = threading.Thread(target=self._ask_again)
            self.second.start()
            self.second.join(timeout=0.5)  # with the write lock held it waits, and ends after this save
        return self._conn.execute(sql, *params)


def test_two_asks_at_the_same_moment_are_one_request(phone, sender):
    device, _app = phone
    conn = db.get_conn()
    user_id = conn.execute("SELECT user_id FROM devices WHERE id = ?", (device,)).fetchone()[0]
    answers = []

    def ask(connection) -> None:
        answers.append(TimeRequests(connection, user_id).ask(device, date.fromisoformat(_today()), None, None))

    racing = _AsksAgainFirst(conn, lambda: _with_conn(ask))
    ask(racing)
    racing.second.join()

    assert conn.execute("SELECT COUNT(*) FROM time_requests").fetchone()[0] == 1
    assert sorted(new for _request, new in answers) == [False, True]


def test_a_request_for_the_whole_phone(phone, sender):
    _device, app = phone

    response = app.send("POST", "/time-requests", {"date": _today(), "package": None})

    assert response.status_code == 201
    assert response.get_json()["package"] is None
    assert "more time on their phone" in sender.sent[0][0]


def test_granting_a_request_adds_the_time_and_the_phone_sees_the_answer(phone, signed_in, sender):
    device, app = phone
    asked = app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()
    assert _limits(signed_in, device)["requests"][0]["id"] == asked["id"]

    response = signed_in.post(f"/api/v1/devices/{device}/managed/time-requests/{asked['id']}",
                              json={"grant": True, "minutes": 60})

    assert response.status_code == 200, response.get_json()
    answer = _usage(app, {})
    assert answer["extra"]["total"] == 60
    assert answer["requests"] == [{"id": asked["id"], "package": None, "status": "granted", "minutes": 60}]
    assert _limits(signed_in, device)["requests"] == []


def test_saying_no_adds_nothing_and_a_second_answer_is_refused(phone, signed_in, sender):
    device, app = phone
    asked = app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()
    url = f"/api/v1/devices/{device}/managed/time-requests/{asked['id']}"

    assert signed_in.post(url, json={"grant": False}).status_code == 200
    again = signed_in.post(url, json={"grant": True, "minutes": 15})

    assert again.status_code == 404
    answer = _usage(app, {})
    assert answer["extra"]["total"] == 0
    assert answer["requests"][0]["status"] == "declined"


def test_two_answers_to_one_request_add_its_time_once(phone, signed_in, sender):
    """internal #463: two parents (or a double click) both read the request as waiting before either answered;
    the check came before the write, so each added the time."""
    _device, app = phone
    asked = app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()
    conn = db.get_conn()
    user_id = conn.execute("SELECT user_id FROM time_requests WHERE id = ?", (asked["id"],)).fetchone()[0]
    requests = TimeRequests(conn, user_id)
    seen_by_both = requests.get(asked["id"])

    first = requests.answer(seen_by_both, 60, ExtraTime(conn, user_id))
    second = requests.answer(seen_by_both, 60, ExtraTime(conn, user_id))

    assert (first, second) == (True, False)
    assert _usage(app, {})["extra"]["total"] == 60


def test_the_device_page_lists_todays_answers_and_time_added_unasked(phone, signed_in, sender):
    device, app = phone
    _report(app, GAME)
    game = app.send("POST", "/time-requests", {"date": _today(), "package": "com.example.game"}).get_json()
    whole = app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()
    url = f"/api/v1/devices/{device}/managed"

    signed_in.post(f"{url}/time-requests/{game['id']}", json={"grant": True, "minutes": 15})
    signed_in.post(f"{url}/time-requests/{whole['id']}", json={"grant": False})
    signed_in.post(f"{url}/extra-time", json={"package": "com.example.game", "minutes": 20})

    limits = _limits(signed_in, device)

    answers = [{k: a[k] for k in ("package", "label", "minutes", "asked")} for a in limits["answers"]]
    assert answers == [
        {"package": "com.example.game", "label": "A Game", "minutes": 15, "asked": True},
        {"package": None, "label": None, "minutes": None, "asked": True},
        {"package": "com.example.game", "label": "A Game", "minutes": 20, "asked": False},
    ]
    assert all(a["at"] for a in limits["answers"])
    assert limits["requests"] == []


def _answers(client, device) -> list[dict]:
    return _limits(client, device)["answers"]


def _events(source="screen-limits") -> list[str]:
    import db
    conn = db.get_conn()
    try:
        return [r["message"] for r in conn.execute("SELECT message FROM system_events WHERE source = ? ORDER BY id",
                                                    (source,))]
    finally:
        conn.close()


def test_a_parent_takes_back_time_added_unasked(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    url = f"/api/v1/devices/{device}/managed/extra-time"
    signed_in.post(url, json={"minutes": 30})
    signed_in.post(url, json={"package": "com.example.game", "minutes": 15})
    whole, game = _answers(signed_in, device)

    response = signed_in.delete(f"{url}/{game['extra_id']}")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"] == {
        "code": "limits.time_taken_back", "text": "Took back 15 minutes. The phones apply it at their next check-in.",
        "params": {"minutes": 15}, "level": "success"}
    assert _usage(app, {})["extra"] == {"total": 30, "apps": {}}
    assert [a["taken_back"] for a in _answers(signed_in, device)] == [False, True]
    assert _events()[-1] == "A parent took back 15 minutes added today for Alex (A Game)."
    assert whole["extra_id"] != game["extra_id"]


def test_ending_no_limit_today_brings_the_limit_back(phone, signed_in):
    device, app = phone
    url = f"/api/v1/devices/{device}/managed/extra-time"
    signed_in.post(url, json={"minutes": 24 * 60})

    response = signed_in.delete(f"{url}/{_answers(signed_in, device)[0]['extra_id']}")

    assert response.get_json()["notice"]["code"] == "limits.unlimited_ended"
    assert _usage(app, {})["extra"]["total"] == 0
    assert _limits(signed_in, device)["today"]["extra"] == 0
    assert _events()[-1] == "A parent ended no limit today for Alex (the whole phone)."


def test_time_given_for_a_request_can_be_taken_back_and_the_request_stays_answered(phone, signed_in, sender):
    device, app = phone
    asked = app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()
    signed_in.post(f"/api/v1/devices/{device}/managed/time-requests/{asked['id']}", json={"grant": True, "minutes": 60})
    answer = _answers(signed_in, device)[0]
    assert answer["asked"] and answer["extra_id"] and not answer["taken_back"]

    signed_in.delete(f"/api/v1/devices/{device}/managed/extra-time/{answer['extra_id']}")

    usage = _usage(app, {})
    assert usage["extra"]["total"] == 0
    assert usage["requests"][0]["status"] == "granted"
    assert _answers(signed_in, device)[0]["taken_back"] is True


def test_a_no_has_nothing_to_take_back(phone, signed_in, sender):
    device, app = phone
    asked = app.send("POST", "/time-requests", {"date": _today(), "package": None}).get_json()
    signed_in.post(f"/api/v1/devices/{device}/managed/time-requests/{asked['id']}", json={"grant": False})

    assert _answers(signed_in, device)[0]["extra_id"] is None


def test_taking_back_twice_another_day_or_another_persons_time_is_refused(phone, signed_in):
    import db
    device, app = phone
    url = f"/api/v1/devices/{device}/managed/extra-time"
    signed_in.post(url, json={"minutes": 30})
    signed_in.post(url, json={"minutes": 20})
    first, second = (a["extra_id"] for a in _answers(signed_in, device))
    conn = db.get_conn()
    try:
        conn.execute("UPDATE extra_time SET day = '2000-01-01' WHERE id = ?", (second,))
    finally:
        conn.close()

    assert signed_in.delete(f"{url}/{first}").status_code == 200
    again = signed_in.delete(f"{url}/{first}")
    old = signed_in.delete(f"{url}/{second}")
    missing = signed_in.delete(f"{url}/999999")

    assert again.status_code == 404 and again.get_json()["error"]["code"] == "limits.extra_gone"
    assert old.status_code == 404 and missing.status_code == 404


def test_asking_on_another_phone_reaches_the_parents_once_the_first_phone_is_someone_elses(
        phone, person, signed_in, api_client, sender):
    first, app = phone
    second, other = _second_phone(api_client, person)
    app.send("POST", "/time-requests", {"date": _today(), "package": None})
    signed_in.patch(f"/api/v1/devices/{first}", json={"assignment": ""})

    other.send("POST", "/time-requests", {"date": _today(), "package": None})

    waiting = signed_in.get("/api/v1/home").get_json()["time_requests"]
    assert [request["device_id"] for request in waiting] == [second]


def test_asking_has_a_daily_cap(phone, sender):
    _device, app = phone
    _report(app, GAME, CHAT)

    def ask_and_answer(conn):
        conn.executemany(
            "INSERT INTO time_requests (user_id, device_id, day, status, created_at) "
            "SELECT user_id, id, ?, 'declined', '2026-11-09T12:00:00Z' FROM devices WHERE user_id IS NOT NULL",
            [(_today(),)] * 10,
        )
        conn.commit()

    _with_conn(ask_and_answer)

    response = app.send("POST", "/time-requests", {"date": _today(), "package": None})

    assert response.status_code == 429
    assert response.get_json()["error"]["code"] == "limits.too_many_requests"


# ---- backups ----

def test_backups_carry_limits(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _set(signed_in, device, apps=[("com.example.game", 30)]).status_code == 200

    data = _backup_and_restore()

    assert len(data["daily_limits"]) == 7
    assert [r["package"] for r in data["app_limits"]] == ["com.example.game"]
    assert _limits(signed_in, device)["days"] == WEEK


def test_an_older_backup_keeps_this_boxs_limits(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _set(signed_in, device, apps=[("com.example.game", 30)]).status_code == 200

    def as_format_17(data):
        data["format_version"] = 17
        del data["daily_limits"]
        del data["app_limits"]

    _backup_and_restore(as_format_17)

    limits = _limits(signed_in, device)
    assert limits["days"] == WEEK
    assert [a["package"] for a in limits["apps"]] == ["com.example.game"]
