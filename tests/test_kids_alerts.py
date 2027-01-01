"""Alerts on a child's device (internal #265, the internal design notes): the
switches and subscriptions (dashboard/services/kids_alerts.py), the Kids
Dashboard's routes and worker (dashboard/kids_page.py), the parents' API
(dashboard/webapi/kids_alerts.py) and the sender (dashboard/alert_sender.py)."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import alert_sender
import db
from alert_sender import AlertMessage, AlertSender
from api_factories import make_device, make_user
from kids_front import KidsFront
from services.kids_alerts import AlertKey, AlertSwitches, DeviceAlerts
from services.web_push import PushAnswer, PushEndpoint, PushKeys, PushTransport, _b64url_encode

IP = "127.0.0.1"
MAC = "aa:bb:cc:dd:ee:20"
MARKED = {"X-OptiGate-Kids": "1"}
ZONE = "America/New_York"
EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"
NOW = datetime(2026, 10, 9, 17, 0, tzinfo=timezone.utc)
REPO = Path(__file__).resolve().parent.parent
WORKER = REPO / "dashboard" / "static" / "kids" / "push-worker.js"


class Browser:
    """A browser's half of a subscription, able to open what it is sent."""

    def __init__(self, name: str = "a") -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.endpoint = f"https://fcm.googleapis.com/fcm/send/{name}"

    def keys(self) -> PushKeys:
        point = self.private_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return PushKeys(_b64url_encode(point), _b64url_encode(self.auth))

    def body(self) -> dict:
        keys = self.keys()
        return {"endpoint": self.endpoint, "keys": {"p256dh": keys.p256dh, "auth": keys.auth}, "installed": False}

    def open(self, body: bytes) -> bytes:
        return http_ece.decrypt(body, private_key=self.private_key, auth_secret=self.auth, version="aes128gcm")


class PushService(PushTransport):
    """Answers every post with the next answer given, and keeps the posts."""

    def __init__(self, *answers: PushAnswer) -> None:
        super().__init__()
        self.posts: list[dict] = []
        self._answers = list(answers)

    def post(self, endpoint, headers, body):
        self.posts.append({"endpoint": endpoint.url, "headers": headers, "body": body})
        return self._answers.pop(0) if self._answers else PushAnswer(201)


def _person(conn, name="Alex", *, alerts=True, youtube=True):
    user_id = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, kids_alerts, created_at) "
        "VALUES (?, ?, 'x', ?, ?, ?)",
        (name.lower(), name, "curated" if youtube else None, 1 if alerts else 0, db.now_iso()),
    ).lastrowid
    return user_id


def _device(conn, user_id, *, mac=MAC, ip=IP):
    now = db.now_iso()
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, 'Tablet', ?, 1, 1, ?)", (mac, user_id, now),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'snapshot', 1)", (device_id, mac, ip, now, now),
    )
    return device_id


def _household_on(conn, *, text="title"):
    AlertKey(conn).ensure()
    db.set_setting(conn, "kids_alerts", "1")
    db.set_setting(conn, "kids_alerts_text", text)
    db.set_setting(conn, "yt_enabled", "1")


def _subscribe(conn, device_id, user_id, browser=None, told_through="2026-10-09T12:00:00Z"):
    browser = browser or Browser()
    DeviceAlerts(conn, device_id).add(PushEndpoint(browser.endpoint), browser.keys(), False, user_id)
    conn.execute("UPDATE push_subscriptions SET told_through = ? WHERE endpoint = ?", (told_through, browser.endpoint))
    return browser


def _news(conn, user_id, title, *, at=NOW - timedelta(minutes=1), seen=False, target=None):
    stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO integration_news (integration, user_id, kind, target_id, title, created_at, seen_at) "
        "VALUES ('youtube', ?, 'channel', ?, ?, ?, ?)",
        (user_id, target or title, title, stamp, stamp if seen else None),
    )


def _schedule(conn, name, user_id, *, lockout=1):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, created_at) VALUES (?, ?, ?, ?)",
        (name, ZONE, lockout, db.now_iso()),
    ).lastrowid
    conn.execute("INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
                 "VALUES (?, ?, '00:00', '00:00')", (schedule_id, EVERY_DAY))
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule_id, user_id))
    return schedule_id


def _run(conn, service, now=NOW):
    AlertSender(conn, transport=service, now=now).run_once()


def _sent(service, browser, index=-1) -> dict:
    import json
    return json.loads(browser.open(service.posts[index]["body"]))


def _row(conn):
    return conn.execute("SELECT * FROM push_subscriptions").fetchone()


@pytest.fixture
def alex(conn):
    user_id = _person(conn)
    device_id = _device(conn, user_id)
    _household_on(conn)
    return user_id, device_id


# ---- off is as if never installed ----

def test_with_alerts_off_nothing_is_offered_served_or_stored(api_client, conn):
    _device(conn, _person(conn))
    conn.commit()

    assert api_client.get("/kids/push-worker.js").status_code == 404
    assert api_client.get("/kids/api/v1/home").get_json()["alerts"] == {
        "offered": False, "public_key": None, "subscribed": False}
    response = api_client.post("/kids/api/v1/alerts", json=Browser().body(), headers=MARKED)

    assert response.status_code == 403 and response.get_json()["error"]["code"] == "kids.alerts.off"
    assert conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0] == 0
    assert AlertKey(conn).get() is None


def test_a_person_without_their_own_switch_is_not_offered_alerts(api_client, conn):
    _device(conn, _person(conn, alerts=False))
    _household_on(conn)
    conn.commit()

    assert api_client.get("/kids/api/v1/home").get_json()["alerts"]["offered"] is False
    assert api_client.post("/kids/api/v1/alerts", json=Browser().body(), headers=MARKED).status_code == 403


def test_a_device_with_no_person_is_never_offered_alerts(api_client, conn):
    _device(conn, None)
    _household_on(conn)
    conn.commit()

    assert api_client.get("/kids/api/v1/home").get_json()["alerts"]["offered"] is False


# ---- subscribing ----

def test_a_device_turns_alerts_on_with_the_boxs_public_key(api_client, conn, alex):
    _user_id, device_id = alex
    conn.commit()
    home = api_client.get("/kids/api/v1/home").get_json()["alerts"]

    assert home["offered"] and home["public_key"] == AlertKey(conn).get().public_key()
    assert not home["subscribed"]

    response = api_client.post("/kids/api/v1/alerts", json=Browser().body(), headers=MARKED)

    assert response.status_code == 201
    assert _row(conn)["device_id"] == device_id
    assert api_client.get("/kids/api/v1/home").get_json()["alerts"]["subscribed"]


def test_a_subscription_starts_from_now_so_the_backlog_is_not_sent(api_client, conn, alex):
    user_id, _device_id = alex
    _news(conn, user_id, "Old news", at=datetime.now(timezone.utc) - timedelta(days=1))
    conn.commit()
    api_client.post("/kids/api/v1/alerts", json=Browser().body(), headers=MARKED)
    service = PushService()

    _run(conn, service, now=datetime.now(timezone.utc))

    assert service.posts == []


@pytest.mark.parametrize("change", [
    {"endpoint": "https://192.168.1.200/push"},
    {"endpoint": "http://fcm.googleapis.com/fcm/send/a"},
    {"endpoint": "https://optigate.home/kids"},
    {"keys": {"p256dh": "nope", "auth": "nope"}},
    {"keys": "not an object"},
    {"keys": None},
])
def test_a_subscription_the_box_should_not_call_is_refused(api_client, conn, alex, change):
    conn.commit()
    response = api_client.post("/kids/api/v1/alerts", json={**Browser().body(), **change}, headers=MARKED)

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] in ("kids.alerts.refused", "validation.invalid")
    assert conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0] == 0


def test_a_write_without_the_kids_header_is_refused(api_client, conn, alex):
    conn.commit()

    assert api_client.post("/kids/api/v1/alerts", json=Browser().body()).status_code == 403


def test_an_unknown_device_cannot_subscribe(api_client, conn):
    _household_on(conn)
    conn.commit()
    response = api_client.post("/kids/api/v1/alerts", json=Browser().body(), headers=MARKED)

    assert response.get_json()["error"]["code"] == "kids.unknown_device"


def test_a_device_keeps_at_most_three_and_a_fourth_replaces_the_oldest(conn, alex):
    user_id, device_id = alex
    browsers = [Browser(str(n)) for n in range(4)]

    for number, browser in enumerate(browsers):
        DeviceAlerts(conn, device_id).add(PushEndpoint(browser.endpoint), browser.keys(), False, user_id)
        conn.execute("UPDATE push_subscriptions SET created_at = ? WHERE endpoint = ?",
                     (f"2026-10-0{number + 1}T00:00:00Z", browser.endpoint))

    kept = [row[0] for row in conn.execute("SELECT endpoint FROM push_subscriptions ORDER BY created_at")]

    assert kept == [browser.endpoint for browser in browsers[1:]]


def test_a_device_removes_only_its_own_subscription(api_client, conn, alex):
    sam = _person(conn, "Sam")
    sams_tablet = _device(conn, sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    theirs = _subscribe(conn, sams_tablet, sam)
    mine = _subscribe(conn, alex[1], alex[0], Browser("mine"))
    conn.commit()

    api_client.post("/kids/api/v1/alerts/remove", json={"endpoint": theirs.endpoint}, headers=MARKED)
    api_client.post("/kids/api/v1/alerts/remove", json={"endpoint": mine.endpoint}, headers=MARKED)

    assert [row[0] for row in conn.execute("SELECT endpoint FROM push_subscriptions")] == [theirs.endpoint]


def test_deleting_a_device_removes_its_subscriptions(conn, alex):
    _subscribe(conn, alex[1], alex[0])

    conn.execute("DELETE FROM devices WHERE id = ?", (alex[1],))

    assert conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0] == 0


# ---- the worker ----

def test_the_worker_is_served_with_its_own_closed_policy_and_never_cached_for_long(api_client, conn, alex):
    conn.commit()
    response = api_client.get("/kids/push-worker.js", headers={KidsFront.HEADER: KidsFront.KIDS})

    assert response.status_code == 200
    assert response.mimetype == "text/javascript"
    assert response.headers["Content-Security-Policy"] == "default-src 'none'"
    assert response.headers["Cache-Control"] == "no-cache"
    assert KidsFront().allows("/kids/push-worker.js")


def test_the_worker_can_never_answer_a_request_or_keep_anything():
    source = WORKER.read_text(encoding="utf-8")
    code = re.sub(r"//[^\n]*", "", source)

    for forbidden in ("\"fetch\"", "'fetch'", "fetch(", "caches", "importScripts", "indexedDB", "eval(", "Function("):
        assert forbidden not in code, forbidden
    assert set(re.findall(r"addEventListener\(\"(\w+)\"", code)) == {"push", "notificationclick"}


def test_the_worker_opens_only_the_kids_dashboards_own_page_never_one_from_the_message():
    code = re.sub(r"//[^\n]*", "", WORKER.read_text(encoding="utf-8"))

    assert 'const NEWS = "/kids#news";' in code
    assert "openWindow(NEWS)" in code and "alert.url" not in code


def test_the_kids_page_policy_allows_only_its_own_worker():
    import kids_page

    assert "worker-src 'self'" in kids_page.KIDS_CSP


# ---- switches ----

def test_switching_the_household_on_makes_the_key_once(conn):
    user_id = _person(conn, alerts=False)

    AlertSwitches(conn).update(True, "title", [user_id])
    first = AlertKey(conn).get().public_key()
    AlertSwitches(conn).update(True, "generic", [user_id])

    assert AlertKey(conn).get().public_key() == first
    assert AlertSwitches(conn).on_for(user_id) and AlertSwitches(conn).generic_text


def test_the_key_is_stored_encrypted(conn):
    AlertKey(conn).ensure()
    stored = conn.execute("SELECT value FROM settings WHERE key = 'kids_alerts_vapid_key'").fetchone()[0]

    assert stored.startswith("enc:v1:")


def test_switching_the_household_off_deletes_every_subscription_and_keeps_the_list(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")

    AlertSwitches(conn).update(False, "title", [alex[0]])

    assert conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM integration_news").fetchone()[0] == 1


def test_switching_a_person_off_deletes_only_their_devices_subscriptions(conn, alex):
    sam = _person(conn, "Sam")
    sams_tablet = _device(conn, sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    _subscribe(conn, alex[1], alex[0])
    theirs = _subscribe(conn, sams_tablet, sam, Browser("sam"))

    AlertSwitches(conn).update(True, "title", [sam])

    assert [row[0] for row in conn.execute("SELECT endpoint FROM push_subscriptions")] == [theirs.endpoint]


def test_an_unknown_text_choice_or_person_is_refused(conn):
    from services.result import ServiceError

    with pytest.raises(ServiceError):
        AlertSwitches(conn).update(True, "loud", [])
    with pytest.raises(ServiceError):
        AlertSwitches(conn).update(True, "title", [999])


# ---- the parents' API ----

def test_parents_switch_alerts_on_and_see_who_has_them(signed_in):
    user_id = make_user("kid1")
    response = signed_in.put("/api/v1/settings/kids-alerts",
                             json={"enabled": True, "text": "generic", "people": [user_id]})

    assert response.status_code == 200 and response.get_json()["notice"]["code"] == "kids_alerts.on"
    assert signed_in.get("/api/v1/settings/kids-alerts").get_json() == {
        "enabled": True, "text": "generic",
        "people": [{"id": user_id, "name": "Alex", "on": True, "devices_on": 0}],
    }


def test_parents_switch_one_person_off(signed_in):
    user_id = make_user("kid1")
    signed_in.put("/api/v1/settings/kids-alerts", json={"enabled": True, "text": "title", "people": [user_id]})

    response = signed_in.put(f"/api/v1/users/{user_id}/kids-alerts", json={"on": False})

    assert response.get_json()["notice"]["code"] == "kids_alerts.person_off"
    assert signed_in.get("/api/v1/settings/kids-alerts").get_json()["people"][0]["on"] is False


def test_the_device_page_lists_its_alerts_without_the_address_and_removes_one(signed_in):
    user_id = make_user("kid1")
    device_id = make_device(MAC, user_id=user_id)
    conn = db.get_conn()
    try:
        browser = _subscribe(conn, device_id, user_id)
    finally:
        conn.close()

    detail = signed_in.get(f"/api/v1/devices/{device_id}")
    alerts = detail.get_json()["alerts"]

    assert [set(alert) for alert in alerts] == [{"id", "installed", "created_at", "last_sent_at"}]
    assert browser.endpoint not in detail.get_data(as_text=True)
    assert signed_in.delete(f"/api/v1/devices/{device_id}/alerts/{alerts[0]['id']}").status_code == 200
    assert signed_in.delete(f"/api/v1/devices/{device_id}/alerts/{alerts[0]['id']}").status_code == 404
    assert signed_in.get(f"/api/v1/devices/{device_id}").get_json()["alerts"] == []


def test_a_subscription_is_removed_only_through_its_own_device(signed_in):
    user_id = make_user("kid1")
    device_id = make_device(MAC, user_id=user_id)
    other = make_device("aa:bb:cc:dd:ee:21")
    conn = db.get_conn()
    try:
        _subscribe(conn, device_id, user_id)
        subscription_id = _row(conn)["id"]
    finally:
        conn.close()

    assert signed_in.delete(f"/api/v1/devices/{other}/alerts/{subscription_id}").status_code == 404


# ---- what is sent ----

def test_one_approval_is_one_alert_naming_it(conn, alex):
    browser = _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)

    assert len(service.posts) == 1
    assert _sent(service, browser) == {"title": "A parent said yes to:", "body": "Blender", "tag": "optigate-new",
                                       "url": "/kids#news", "icon": "/static/icons/icon-192.png"}
    assert _row(conn)["told_through"] == (NOW - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_nothing_is_sent_twice(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)
    _run(conn, service, now=NOW + timedelta(minutes=10))

    assert len(service.posts) == 1


def test_fifty_approvals_in_a_minute_are_one_summary(conn, alex):
    browser = _subscribe(conn, alex[1], alex[0])
    for number in range(50):
        _news(conn, alex[0], f"Channel {number}", at=NOW - timedelta(seconds=60 - number))
    service = PushService()

    _run(conn, service)

    assert len(service.posts) == 1
    sent = _sent(service, browser)
    assert sent["title"] == "50 new things for you"
    assert sent["body"] == "Channel 49, Channel 48 and 48 more"


def test_the_generic_wording_names_nothing(conn, alex):
    _household_on(conn, text="generic")
    browser = _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)

    assert _sent(service, browser)["title"] == "Something new is ready for you"
    assert "Blender" not in str(_sent(service, browser))


def test_every_message_is_the_same_length_whatever_it_says():
    short = AlertMessage(["A"], False).payload()
    long = AlertMessage(["A much longer channel title " * 3, "Another"], False).payload()

    assert len(short) == len(long) == AlertMessage.PADDED_BYTES


def test_what_the_child_has_already_seen_is_not_sent(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender", seen=True)
    service = PushService()

    _run(conn, service)

    assert service.posts == []


def test_an_integration_switched_off_sends_nothing(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    db.set_setting(conn, "yt_enabled", "0")
    service = PushService()

    _run(conn, service)

    assert service.posts == []


def test_an_entry_still_being_written_waits_a_few_seconds(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender", at=NOW - timedelta(seconds=2))
    service = PushService()

    _run(conn, service)
    assert service.posts == []

    _run(conn, service, now=NOW + timedelta(seconds=10))
    assert len(service.posts) == 1


def test_a_device_only_ever_gets_its_own_persons_entries(conn, alex):
    sam = _person(conn, "Sam")
    _subscribe(conn, alex[1], alex[0])
    _news(conn, sam, "Not for Alex")
    service = PushService()

    _run(conn, service)

    assert service.posts == []


def test_a_device_given_to_another_person_is_not_sent_their_backlog(conn, alex):
    sam = _person(conn, "Sam")
    _subscribe(conn, alex[1], alex[0])
    _news(conn, sam, "Sam's old news")
    conn.execute("UPDATE devices SET user_id = ? WHERE id = ?", (sam, alex[1]))
    service = PushService()

    _run(conn, service)

    assert service.posts == []
    assert _row(conn)["user_id"] == sam

    _news(conn, sam, "New for Sam", at=NOW + timedelta(minutes=1))
    _run(conn, service, now=NOW + timedelta(minutes=5))

    assert len(service.posts) == 1


def test_during_a_lockout_nothing_is_sent_and_afterwards_one_summary_once(conn, alex):
    browser = _subscribe(conn, alex[1], alex[0])
    bedtime = _schedule(conn, "Bedtime", alex[0])
    _news(conn, alex[0], "Blender")
    _news(conn, alex[0], "Numberphile", at=NOW - timedelta(seconds=30))
    service = PushService()

    _run(conn, service)
    assert service.posts == []

    conn.execute("DELETE FROM schedules WHERE id = ?", (bedtime,))
    _run(conn, service, now=NOW + timedelta(minutes=1))
    _run(conn, service, now=NOW + timedelta(minutes=10))

    assert len(service.posts) == 1
    assert _sent(service, browser)["title"] == "2 new things for you"


def test_a_lockout_a_shift_turned_on_is_quiet_too(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    bedtime = _schedule(conn, "Bedtime", alex[0])
    conn.execute("DELETE FROM schedule_windows WHERE schedule_id = ?", (bedtime,))
    conn.execute(
        "INSERT INTO schedule_overrides (user_id, schedule_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (alex[0], bedtime, (NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"), db.now_iso()),
    )
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)

    assert service.posts == []


def test_a_schedule_that_is_not_a_lockout_never_silences_alerts(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _schedule(conn, "School", alex[0], lockout=0)
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)

    assert len(service.posts) == 1


def test_while_paused_nothing_is_sent(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    conn.execute("UPDATE users SET paused_at = ? WHERE id = ?", (db.now_iso(), alex[0]))
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)

    assert service.posts == []


# ---- limits ----

def test_at_most_one_alert_every_two_minutes(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "First")
    service = PushService()
    _run(conn, service)

    _news(conn, alex[0], "Second", at=NOW + timedelta(seconds=10))
    _run(conn, service, now=NOW + timedelta(minutes=1))
    assert len(service.posts) == 1

    _run(conn, service, now=NOW + timedelta(minutes=2))
    assert len(service.posts) == 2


def test_at_most_ten_alerts_an_hour(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    service = PushService()

    for number in range(12):
        moment = NOW + timedelta(minutes=3 * number)
        _news(conn, alex[0], f"Channel {number}", at=moment - timedelta(seconds=30))
        _run(conn, service, now=moment)

    assert len(service.posts) == 10

    _run(conn, service, now=NOW + timedelta(minutes=61))
    assert len(service.posts) == 11


# ---- the push service's answers ----

@pytest.mark.parametrize("status", [404, 410])
def test_a_subscription_the_push_service_no_longer_has_is_deleted(conn, alex, status):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")

    _run(conn, PushService(PushAnswer(status)))

    assert _row(conn) is None


def test_a_busy_push_service_is_waited_for_and_then_tried_again(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService(PushAnswer(429, retry_after=120))

    _run(conn, service)
    assert _row(conn)["retry_after"] == (NOW + timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%SZ")

    _run(conn, service, now=NOW + timedelta(seconds=60))
    assert len(service.posts) == 1

    _run(conn, service, now=NOW + timedelta(seconds=121))
    assert len(service.posts) == 2 and _row(conn)["failures"] == 0


def test_no_connection_waits_longer_each_time_but_never_deletes(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService(*[PushAnswer(None)] * 20)
    moment = NOW

    for _ in range(20):
        _run(conn, service, now=moment)
        moment += timedelta(hours=1)

    assert _row(conn) is not None and _row(conn)["failures"] == 20


def test_ten_refusals_in_a_row_delete_the_subscription_and_say_so(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService(*[PushAnswer(403)] * 10)
    moment = NOW

    for _ in range(10):
        _run(conn, service, now=moment)
        moment += timedelta(hours=1)

    assert _row(conn) is None
    events = conn.execute("SELECT message FROM system_events WHERE source = 'kids_alerts'").fetchall()
    assert len(events) == 1 and "Tablet" in events[0][0]


def test_a_push_service_name_that_now_resolves_inside_the_home_is_refused_without_calling_it(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    transport = PushTransport(resolve=lambda host, port, type: [(2, 1, 6, "", ("192.168.1.200", port))],
                              connection=lambda *args: pytest.fail("connected"))

    AlertSender(conn, transport=transport, now=NOW).run_once()

    assert _row(conn)["failures"] == 1


def test_a_send_is_signed_and_short_lived(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    service = PushService()

    _run(conn, service)

    headers = service.posts[0]["headers"]
    assert headers["TTL"] == "3600" and headers["Topic"] == "optigate-alert"
    assert headers["Authorization"].startswith("vapid t=")


def test_the_sender_does_nothing_while_alerts_are_off(conn, alex):
    _subscribe(conn, alex[1], alex[0])
    _news(conn, alex[0], "Blender")
    db.set_setting(conn, "kids_alerts", "0")
    service = PushService()

    _run(conn, service)

    assert service.posts == []


def test_the_sender_thread_keeps_running_after_a_failed_pass(monkeypatch):
    import threading

    passes = []

    class Failing:
        def __init__(self, conn):
            pass

        def run_once(self):
            passes.append(1)
            raise RuntimeError("boom")

    monkeypatch.setattr(alert_sender, "AlertSender", Failing)
    stop = threading.Event()
    thread = alert_sender.start(interval=0.01, stop_event=stop)

    deadline = time.monotonic() + 5
    while len(passes) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    stop.set()
    thread.join(timeout=2)

    assert len(passes) >= 3 and not thread.is_alive()
