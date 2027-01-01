"""What a parent did on a managed phone itself (services/phone_overrides.py,
POST /managed/api/v1/overrides): added time, an ended pause or lock,
bedtime and downtime off. Each is acted on once."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

import db
import schedule_eval
from api_factories import make_device
from services.phone_overrides import EVENT_SOURCE
from test_app_approvals import CHAT, GAME, _report, person, phone, sender  # noqa: F401 -- fixtures
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from test_screen_limits import _limits, _today, _usage
from test_screen_time import _downtime_apps, _plan, _schedule


def _send(app, *overrides):
    return app.send("POST", "/overrides", {"overrides": list(overrides)})


def _extra(override_id="x1", minutes=30, package=None, day=None):
    return {"id": override_id, "kind": "extra_time", "at_ms": int(time.time() * 1000), "day": day or _today(),
            "package": package, "minutes": minutes, "until_ms": None}


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def test_time_added_on_the_phone_counts_and_is_listed(phone, signed_in):
    device, app = phone
    _report(app, GAME)

    response = _send(app, _extra("a", 30), _extra("b", 15, package="com.example.game"))

    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"done": ["a", "b"]}
    assert _usage(app, {})["extra"] == {"total": 30, "apps": {"com.example.game": 15}}
    answers = _limits(signed_in, device)["answers"]
    assert [(a["minutes"], a["on_phone"], a["asked"]) for a in answers] == [(30, True, False), (15, True, False)]
    assert _events()[0] == "A parent added 30 minutes on Spare phone itself, for Alex (the whole phone)."


def test_a_resend_is_only_confirmed(phone):
    _device, app = phone

    _send(app, _extra("a", 30))
    again = _send(app, _extra("a", 30))

    assert again.get_json() == {"done": ["a"]}
    assert _usage(app, {})["extra"]["total"] == 30
    assert len(_events()) == 1


@pytest.mark.parametrize("table", ["managed_overrides", "system_events"])
def test_time_whose_save_failed_part_way_counts_once_when_the_phone_sends_it_again(phone, table):
    _device, app = phone
    _with_conn(lambda conn: conn.execute(
        f"CREATE TRIGGER broken BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT, 'disk trouble'); END"))
    assert _send(app, _extra("a", 30)).status_code == 500
    _with_conn(lambda conn: conn.execute("DROP TRIGGER broken"))

    response = _send(app, _extra("a", 30))

    assert response.get_json() == {"done": ["a"]}
    assert _usage(app, {})["extra"]["total"] == 30
    assert len(_events()) == 1


def test_time_for_a_day_too_old_is_confirmed_but_not_counted(phone):
    _device, app = phone

    response = _send(app, _extra("old", 30, day="2000-01-01"))

    assert response.get_json() == {"done": ["old"]}
    assert _usage(app, {})["extra"]["total"] == 0
    assert "too late" in _events()[0]


def test_an_ended_pause_clears_the_hold(phone, signed_in):
    device, app = phone
    signed_in.put(f"/api/v1/devices/{device}/managed/hold", json={"hold": "pause"})

    _send(app, {"id": "h", "kind": "hold_ended", "at_ms": int(time.time() * 1000) + 5000})

    assert _row("managed_devices", device)["hold"] is None
    assert _events() == ["A parent ended the pause on Spare phone itself."]


def test_a_newer_hold_from_the_dashboard_stays(phone, signed_in):
    device, app = phone
    signed_in.put(f"/api/v1/devices/{device}/managed/hold", json={"hold": "lock"})
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET hold_at = '2999-01-01T00:00:00Z'"))

    _send(app, {"id": "h", "kind": "hold_ended", "at_ms": int(time.time() * 1000)})

    assert _row("managed_devices", device)["hold"] == "lock"
    assert "stays" in _events()[0]


def _named_hold(app) -> str:
    return app.heartbeat().get_json()["policy"]["hold_since"]


def test_the_pause_the_phone_names_ends_whatever_the_two_clocks_say(phone, signed_in):
    device, app = phone
    signed_in.put(f"/api/v1/devices/{device}/managed/hold", json={"hold": "pause"})

    _send(app, {"id": "h", "kind": "hold_ended", "at_ms": 1000, "hold_since": _named_hold(app)})

    assert _row("managed_devices", device)["hold"] is None


def test_a_pause_set_after_the_one_the_phone_names_stays_whatever_the_two_clocks_say(phone, signed_in):
    device, app = phone
    signed_in.put(f"/api/v1/devices/{device}/managed/hold", json={"hold": "pause"})
    ended = _named_hold(app)
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET hold_at = '2026-01-01T00:00:00Z'"))

    _send(app, {"id": "h", "kind": "hold_ended", "at_ms": int(time.time() * 1000) + 60_000, "hold_since": ended})

    assert _row("managed_devices", device)["hold"] == "pause"
    assert "stays" in _events()[0]


def _bedtime_off(app, minutes: int = 60, override_id: str = "s"):
    now_ms = int(time.time() * 1000)
    return _send(app, {"id": override_id, "kind": "screen_time_off", "at_ms": now_ms,
                       "until_ms": now_ms + minutes * 60_000})


def _active(device: int, schedule_id: int, moment: datetime) -> bool:
    def work(conn):
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        dev = conn.execute("SELECT * FROM devices WHERE id = ?", (device,)).fetchone()
        return schedule_eval.schedule_is_active_for_device(conn, row, dev, moment)

    return _with_conn(work)


def _locked_out(device: int, moment: datetime) -> bool:
    def work(conn):
        dev = conn.execute("SELECT * FROM devices WHERE id = ?", (device,)).fetchone()
        return schedule_eval.is_full_lockout_active(conn, dev, moment)

    return _with_conn(work)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def test_bedtime_off_goes_into_events(phone):
    _device, app = phone

    _bedtime_off(app)

    assert _events()[0].startswith("A parent turned bedtime and downtime off on Spare phone itself until ")


def test_bedtime_off_lifts_the_internet_lockout_until_its_end(phone, person):
    device, app = phone
    _schedule("Bedtime", "00:00", "00:00", lockout=True, user_id=person)
    assert _locked_out(device, _now())

    _bedtime_off(app, minutes=60)

    assert not _locked_out(device, _now())
    assert _locked_out(device, _now() + timedelta(minutes=61))
    first = _plan(device, _now())[0]
    assert first["bedtime"] and first["start"] > _now().strftime("%Y-%m-%dT%H:%M:%SZ")


def test_bedtime_off_lifts_downtime_but_not_other_schedules(phone, person):
    device, app = phone
    homework = _schedule("Homework", "00:00", "00:00", lockout=False, user_id=person)
    _downtime_apps(homework, "com.example.game")
    school = _schedule("School", "00:00", "00:00", lockout=False, user_id=person)

    _bedtime_off(app)

    assert not _active(device, homework, _now())
    assert _active(device, school, _now())


def test_lifting_a_forced_bedtime_lets_the_other_schedules_run(phone, person):
    device, app = phone
    bedtime = _schedule("Bedtime", "03:00", "03:01", lockout=True, user_id=person)
    free_time = _schedule("Free time", "00:00", "00:00", lockout=False, user_id=person)

    def force_bedtime(conn):
        conn.execute(
            "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (bedtime, person, db.now_iso(), (_now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")),
        )
        conn.commit()

    _with_conn(force_bedtime)
    assert _locked_out(device, _now()) and not _active(device, free_time, _now())

    _bedtime_off(app, minutes=60)

    assert not _locked_out(device, _now())
    assert _active(device, free_time, _now())
    assert _locked_out(device, _now() + timedelta(minutes=61))
    assert not _active(device, free_time, _now() + timedelta(minutes=61))


def test_a_later_end_wins(phone, person):
    device, app = phone

    _bedtime_off(app, minutes=60, override_id="a")
    _bedtime_off(app, minutes=30, override_id="b")

    until = _row("managed_devices", device)["screen_time_off_until"]
    assert until > (_now() + timedelta(minutes=45)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_device_page_shows_it_and_a_parent_can_end_it(phone, person, signed_in):
    device, app = phone
    _schedule("Bedtime", "00:00", "00:00", lockout=True, user_id=person)
    _bedtime_off(app)

    managed = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]
    assert managed["screen_time_off_until"] is not None

    response = signed_in.delete(f"/api/v1/devices/{device}/managed/screen-time-off")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.screen_time_back_on"
    assert signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["screen_time_off_until"] is None
    assert _locked_out(device, _now())
    assert _events()[-1] == "A parent turned bedtime and downtime back on for Spare phone on the dashboard."


def test_home_the_childrens_list_and_the_childs_page_name_the_phone(phone, person, signed_in):
    device, app = phone
    make_device("aa:bb:cc:dd:ee:99", label="Tablet", user_id=person)
    _schedule("Bedtime", "00:00", "00:00", lockout=True, user_id=person)

    def cards() -> list[dict]:
        [home] = signed_in.get("/api/v1/home").get_json()["children"]
        [listed] = signed_in.get("/api/v1/users").get_json()["items"]
        return [home, listed, signed_in.get(f"/api/v1/users/{person}").get_json()["now"]]

    assert [card["phones_screen_time_off"] for card in cards()] == [[], [], []]

    _bedtime_off(app)

    for card in cards():
        assert [s["name"] for s in card["schedules"]] == ["Bedtime"], "it still holds the tablet"
        [entry] = card["phones_screen_time_off"]
        assert entry["device_id"] == device and entry["label"] == "Spare phone" and entry["until"]


def test_ending_it_when_it_isnt_on_logs_nothing(phone, signed_in):
    device, _app = phone

    assert signed_in.delete(f"/api/v1/devices/{device}/managed/screen-time-off").status_code == 200
    assert _events() == []


def test_only_the_phone_itself_can_send_them(phone, api_client):
    _device, app = phone

    stranger = Phone(api_client)
    assert _send(stranger, _extra("a", 30)).status_code == 403
    assert _usage(app, {})["extra"]["total"] == 0


@pytest.mark.parametrize("bad", [
    pytest.param({"id": "bad", "kind": "everything_off", "at_ms": 1}, id="unknown-kind"),
    pytest.param(_extra("bad", 0), id="no-minutes"),
    pytest.param(_extra("bad", 1441), id="more-than-a-day"),
])
def test_a_bad_override_is_left_out_and_the_others_count(phone, bad):
    _device, app = phone

    response = _send(app, bad, _extra("good", 30))

    assert response.get_json() == {"done": ["good"]}
    assert _usage(app, {})["extra"]["total"] == 30


def test_more_changes_than_one_request_takes_are_done_a_hundred_at_a_time(phone):
    _device, app = phone

    response = _send(app, *[_extra(f"x{n}", 1) for n in range(130)])

    assert response.get_json()["done"] == [f"x{n}" for n in range(100)]


def test_bedtime_off_lasts_a_week_at_most(phone):
    device, app = phone

    _bedtime_off(app, minutes=400 * 24 * 60)

    until = datetime.fromisoformat(_row("managed_devices", device)["screen_time_off_until"])
    assert until <= datetime.now(timezone.utc) + timedelta(days=7, minutes=1)
