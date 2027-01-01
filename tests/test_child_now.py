"""What a child's own page adds to Home's card (internal #771): what comes on
next, the apps used most, and which devices are online."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import db
from api_factories import make_device, make_schedule, make_user
from services import devices, pausing
from services.child_now import ChildCards, ChildDevices, ChildrenList
from services.presence import Presence
from services.schedule_reach import Target, TargetNow
from services.timefmt import iso_utc_dt

EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"
NOW = datetime(2026, 9, 14, 12, 0, tzinfo=timezone.utc)
TODAY = "2026-09-14"
LIMIT = Presence.ONLINE_WITHIN
MAC = "aa:bb:cc:dd:ee:01"


@pytest.fixture
def conn(api_app):
    conn = db.get_conn()
    yield conn
    conn.close()


@pytest.fixture
def ava(conn) -> int:
    return make_user(username="ava", display_name="Ava")


def _seen(conn, mac: str, ago: timedelta) -> None:
    at = iso_utc_dt(NOW - ago)
    conn.execute("INSERT INTO device_bindings (mac_address, ipv4_address, first_seen_at, last_seen_at, source) "
                 "VALUES (?, ?, ?, ?, 'snapshot')", (mac, f"192.168.1.{200 + int(mac[-1])}", at, at))


def _manage(conn, device: int, ago: timedelta | None = None, battery: int = 71) -> int:
    """The device has the OptiGate app, which last checked in `ago`."""
    heartbeat = json.dumps({"battery_percent": battery}) if ago is not None else None
    at = iso_utc_dt(NOW - ago) if ago is not None else None
    return conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, heartbeat, heartbeat_at) "
        "VALUES (?, ?, '0.1.0', ?, ?, ?)", (device, f"key-{device}", iso_utc_dt(NOW), heartbeat, at)).lastrowid


def _use(conn, managed: int, package: str, minutes: int, label: str | None = None, day: str = TODAY) -> None:
    conn.execute("INSERT INTO managed_device_usage (managed_device_id, day, package, minutes) VALUES (?, ?, ?, ?)",
                 (managed, day, package, minutes))
    if label:
        conn.execute("INSERT INTO managed_device_apps (managed_device_id, package, label, preloaded, pausable, first_seen_at) "
                     "VALUES (?, ?, ?, 0, 1, ?)", (managed, package, label, iso_utc_dt(NOW)))


# ---- what comes on next ----

def test_the_schedule_that_follows(conn, ava):
    make_schedule("Free time", windows=((EVERY_DAY, "11:00", "21:00"),), user_ids=[ava])
    make_schedule("Bedtime", windows=((EVERY_DAY, "21:00", "06:30"),), user_ids=[ava], lockout_all=1)

    assert TargetNow(conn, Target.person(conn, ava), NOW).then() == {"name": "Bedtime", "lockout_all": True}


def test_a_fallback_follows_when_it_takes_over(conn, ava):
    make_schedule("School", windows=((EVERY_DAY, "08:00", "15:00"),), user_ids=[ava])
    make_schedule("Free time", windows=((EVERY_DAY, "00:00", "00:00"),), user_ids=[ava], is_fallback=1)

    assert TargetNow(conn, Target.person(conn, ava), NOW).then() == {"name": "Free time", "lockout_all": False}


@pytest.mark.parametrize("windows", [
    pytest.param((), id="nothing-on"),
    pytest.param(((EVERY_DAY, "11:00", "13:00"),), id="nothing-follows"),
    pytest.param(((EVERY_DAY, "00:00", "00:00"),), id="no-end"),
])
def test_nothing_follows(conn, ava, windows):
    if windows:
        make_schedule("Homework", windows=windows, user_ids=[ava])

    assert TargetNow(conn, Target.person(conn, ava), NOW).then() is None


# ---- the apps used most ----

def test_the_most_used_apps_add_up_over_phones(conn, ava):
    first, second = (_manage(conn, make_device(f"aa:bb:cc:dd:ee:0{n}", user_id=ava)) for n in (1, 2))
    _use(conn, first, "org.example.chat", 30, "Messages")
    _use(conn, second, "org.example.chat", 10, "Messages")
    _use(conn, first, "org.example.video", 25, "Videos")
    _use(conn, first, "org.example.chess", 5, "Chess")
    _use(conn, first, "org.example.notes", 1, "Notes")
    _use(conn, first, "org.example.idle", 0, "Never opened")
    _use(conn, first, "org.example.gone", 90)

    assert ChildCards(conn, NOW).one(ava)["most_used"] == [
        {"label": "Messages", "minutes": 40}, {"label": "Videos", "minutes": 25}, {"label": "Chess", "minutes": 5}]


def test_the_most_used_apps_are_this_childs_and_todays(conn, ava):
    ben = make_user(username="ben", display_name="Ben")
    _use(conn, _manage(conn, make_device("aa:bb:cc:dd:ee:01", user_id=ben)), "org.example.chat", 30, "Messages")
    _use(conn, _manage(conn, make_device("aa:bb:cc:dd:ee:02", user_id=ava)), "org.example.chat", 9, "Messages",
         day="2026-09-13")

    assert ChildCards(conn, NOW).one(ava)["most_used"] == []


# ---- online, or last seen ----

@pytest.mark.parametrize(("ago", "online"), [
    pytest.param(timedelta(0), True, id="now"),
    pytest.param(LIMIT, True, id="at-the-limit"),
    pytest.param(LIMIT + timedelta(seconds=1), False, id="past-the-limit"),
])
def test_online_is_seen_lately_on_the_home_network(conn, ava, ago, online):
    make_device(MAC, user_id=ava)
    _seen(conn, MAC, ago)

    [device] = ChildDevices(conn, NOW).of(ava)

    assert device["online"] is online
    assert device["last_seen_at"] == iso_utc_dt(NOW - ago)


def test_a_device_never_seen(conn, ava):
    make_device(MAC, user_id=ava)

    [device] = ChildDevices(conn, NOW).of(ava)

    assert (device["online"], device["last_seen_at"], device["has_app"], device["battery_percent"]) == (
        False, None, False, None)


def test_a_phone_away_from_home_is_online_while_its_app_checks_in(conn, ava):
    phone = make_device(MAC, user_id=ava)
    _seen(conn, MAC, timedelta(days=2))
    _manage(conn, phone, ago=timedelta(minutes=5))

    [device] = ChildDevices(conn, NOW).of(ava)

    assert (device["online"], device["last_seen_at"]) == (True, iso_utc_dt(NOW - timedelta(minutes=5)))
    assert (device["has_app"], device["battery_percent"]) == (True, 71)


def test_an_old_battery_reading_is_left_out(conn, ava):
    phone = make_device(MAC, user_id=ava)
    _seen(conn, MAC, timedelta(0))
    _manage(conn, phone, ago=LIMIT + timedelta(minutes=1))

    [device] = ChildDevices(conn, NOW).of(ava)

    assert (device["online"], device["has_app"], device["battery_percent"]) == (True, True, None)


def test_each_device_is_judged_by_itself(conn, ava):
    for number, ago in ((1, timedelta(0)), (2, timedelta(days=1))):
        make_device(f"aa:bb:cc:dd:ee:0{number}", label=f"Device {number}", user_id=ava)
        _seen(conn, f"aa:bb:cc:dd:ee:0{number}", ago)

    assert [(d["label"], d["online"]) for d in ChildDevices(conn, NOW).of(ava)] == [
        ("Device 1", True), ("Device 2", False)]


def test_devices_are_counted_for_each_child(conn, ava):
    ben, chloe = make_user(username="ben", display_name="Ben"), make_user(username="chloe", display_name="Chloe")
    for number, child, ago in ((1, ava, timedelta(0)), (2, ava, timedelta(days=1)), (3, ben, timedelta(days=1))):
        make_device(f"aa:bb:cc:dd:ee:0{number}", user_id=child)
        _seen(conn, f"aa:bb:cc:dd:ee:0{number}", ago)
    make_device("aa:bb:cc:dd:ee:04")
    phone = make_device("aa:bb:cc:dd:ee:05", user_id=ava)
    _manage(conn, phone, ago=timedelta(minutes=5))

    counts = {child["id"]: (child["device_count"], child["online_count"]) for child in ChildrenList(conn, NOW).all()}

    assert counts == {ava: (3, 2), ben: (1, 0), chloe: (0, 0)}


# ---- the page's answer ----

def test_the_page_gets_homes_card_and_more(signed_in):
    ava = make_user(username="ava", display_name="Ava")

    now = signed_in.get(f"/api/v1/users/{ava}").get_json()["now"]

    [card] = signed_in.get("/api/v1/home").get_json()["children"]
    assert now == {**card, "then": None, "most_used": []}


# ---- what a device's row on the child's page offers ----

@pytest.mark.parametrize("pause, by", [
    (None, None),
    (lambda conn, child, device: devices.pause_device(conn, device), "device"),
    (lambda conn, child, device: pausing.pause_user(conn, child), "person"),
    (lambda conn, child, device: devices.pause_all(conn, None), "house"),
], ids=["not-paused", "its-own", "the-childs", "the-houses"])
def test_a_device_says_whose_pause_holds_it(conn, pause, by):
    ava = make_user()
    tablet = make_device(user_id=ava)
    if pause:
        pause(conn, ava, tablet)

    [device] = ChildDevices(conn, NOW).of(ava)

    assert (device["pause"] or {"by": None})["by"] == by


@pytest.mark.parametrize("flags, waits", [
    ({"is_authenticated": 0}, True), ({"is_authenticated": 0, "ignored": 1}, False), ({}, False),
], ids=["nobody-signed-in", "not-filtered", "signed-in"])
def test_a_device_waits_until_someone_signs_in(conn, flags, waits):
    ava = make_user()
    make_device(user_id=ava, **flags)
    assert ChildDevices(conn, NOW).of(ava)[0]["pending"] is waits
