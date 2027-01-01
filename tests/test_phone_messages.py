"""Messages from a parent to the children's phones (internal #532,
services/phone_messages.py): sent to one phone, a person's phones or every
phone; the phone hears through its held connection, fetches them signed,
and says which it showed and which the child opened."""
from __future__ import annotations

import threading
import time

import managed_api
from api_factories import make_device, make_user
from services import phone_messages
from test_locate_now import LONG_HOLD_SECONDS, SHORT_HOLD_SECONDS, _wait
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

HELLO = {"sender": "Mom", "text": "Dinner is ready"}


def _send(client, device, message=None):
    return client.post(f"/api/v1/devices/{device}/managed/messages", json=message or HELLO)


def _log(client, device):
    return client.get(f"/api/v1/devices/{device}/managed/messages").get_json()["messages"]


def _fetch(phone):
    return phone.send("GET", "/messages").get_json()["messages"]


def _seen(phone, delivered=(), opened=()):
    return phone.send("POST", "/messages", {"delivered": list(delivered), "opened": list(opened)})


def test_a_message_reaches_the_phone_and_its_log_follows(enrolled, signed_in):
    device, phone = enrolled

    response = _send(signed_in, device)

    assert response.status_code == 201
    assert response.get_json()["notice"]["code"] == "managed.messages.sent"
    assert phone.heartbeat().get_json()["policy"]["messages"] is True
    [message] = _fetch(phone)
    assert message["sender"] == "Mom"
    assert message["text"] == "Dinner is ready"
    assert message["delivered"] is False
    assert _log(signed_in, device)[0]["phones"][0]["state"] == "sent"

    assert _seen(phone, delivered=[message["id"]]).status_code == 204

    assert phone.heartbeat().get_json()["policy"]["messages"] is False
    assert _fetch(phone)[0]["delivered"] is True
    assert _log(signed_in, device)[0]["phones"][0]["state"] == "delivered"

    _seen(phone, opened=[message["id"]])

    assert _log(signed_in, device)[0]["phones"][0]["state"] == "opened"


def test_the_sending_is_an_events_entry_without_the_text(enrolled, signed_in):
    device, _phone = enrolled

    _send(signed_in, device)

    events = _with_conn(lambda conn: conn.execute(
        "SELECT message FROM system_events WHERE source = ?", (phone_messages.EVENT_SOURCE,),
    ).fetchall())
    assert len(events) == 1
    assert "Mom" in events[0][0] and "Spare phone" in events[0][0]
    assert "Dinner" not in events[0][0]


def test_an_opened_message_counts_as_delivered(enrolled, signed_in):
    device, phone = enrolled
    _send(signed_in, device)
    [message] = _fetch(phone)

    _seen(phone, opened=[message["id"]])

    assert phone.heartbeat().get_json()["policy"]["messages"] is False


def test_a_phone_cannot_acknowledge_another_phones_message(enrolled, signed_in, api_client):
    device, phone = enrolled
    other_device = make_device(mac="aa:bb:cc:dd:ee:02", label="Other phone")
    other = Phone(api_client)
    assert other.enrol(_token(other_device)).status_code == 201
    _send(signed_in, other_device)
    [message] = _fetch(other)

    _seen(phone, delivered=[message["id"]], opened=[message["id"]])

    row = _with_conn(lambda conn: dict(conn.execute("SELECT * FROM managed_messages").fetchone()))
    assert row["delivered_at"] is None and row["opened_at"] is None
    assert _fetch(phone) == []


def test_text_is_plain_and_bounded(enrolled, signed_in):
    device, phone = enrolled

    _send(signed_in, device, {"sender": "Mom\u0007", "text": "  Come home\nnow\u001b  "})

    [message] = _fetch(phone)
    assert message["sender"] == "Mom"
    assert message["text"] == "Come home\nnow"

    too_long = _send(signed_in, device, {"sender": "Mom", "text": "x" * (phone_messages.MAX_TEXT + 1)})
    assert too_long.status_code == 400
    assert too_long.get_json()["error"]["code"] == "managed.messages.long_text"

    empty = _send(signed_in, device, {"sender": "Mom", "text": "\u0007 "})
    assert empty.get_json()["error"]["code"] == "managed.messages.no_text"

    no_sender = _send(signed_in, device, {"sender": " ", "text": "hi"})
    assert no_sender.status_code == 400


def test_a_phone_is_not_flooded(enrolled, signed_in, monkeypatch):
    device, _phone = enrolled
    monkeypatch.setattr(phone_messages, "MAX_PER_WINDOW", 2)

    assert _send(signed_in, device).status_code == 201
    assert _send(signed_in, device).status_code == 201
    response = _send(signed_in, device)

    assert response.status_code == 429
    assert response.get_json()["error"]["code"] == "managed.messages.busy"


def test_old_messages_are_deleted(enrolled, signed_in):
    device, phone = enrolled
    _send(signed_in, device)
    _with_conn(lambda conn: conn.execute("UPDATE managed_messages SET sent_at = '2020-01-01T00:00:00Z'"))

    assert _log(signed_in, device) == []
    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_messages").fetchone()[0]) == 0


def test_a_phone_being_removed_gets_none(enrolled, signed_in):
    device, _phone = enrolled
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET removal_requested_at = '2026-01-01T00:00:00Z'"))

    assert _send(signed_in, device).status_code == 404
    everyone = signed_in.post("/api/v1/managed/messages", json=HELLO)
    assert everyone.status_code == 409
    assert everyone.get_json()["error"]["code"] == "managed.messages.no_phones"


def test_a_person_and_everyone_reach_their_phones(enrolled, signed_in):
    device, phone = enrolled
    person = make_user()
    other = make_user(username="kid2", display_name="Sam")

    assert signed_in.post(f"/api/v1/users/{person}/messages", json=HELLO).status_code == 409
    assert signed_in.get(f"/api/v1/users/{person}/messages").get_json()["phones"] == 0

    _with_conn(lambda conn: conn.execute("UPDATE devices SET user_id = ? WHERE id = ?", (person, device)))
    assert signed_in.post(f"/api/v1/users/{person}/messages", json=HELLO).status_code == 201
    assert signed_in.post("/api/v1/managed/messages", json={"sender": "Dad", "text": "Bedtime"}).status_code == 201

    assert [m["text"] for m in _fetch(phone)] == ["Bedtime", "Dinner is ready"]
    person_log = signed_in.get(f"/api/v1/users/{person}/messages").get_json()["messages"]
    assert [m["sender"] for m in person_log] == ["Dad", "Mom"]
    assert signed_in.get(f"/api/v1/users/{other}/messages").get_json()["messages"] == []
    assert len(signed_in.get("/api/v1/managed/messages").get_json()["messages"]) == 2
    assert signed_in.get("/api/v1/managed/messages").get_json()["phones"] == 1
    assert signed_in.get(f"/api/v1/users/{person}/messages").get_json()["phones"] == 1
    assert signed_in.get("/api/v1/users/9999/messages").status_code == 404


def test_a_message_ends_a_wait_already_open(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", LONG_HOLD_SECONDS)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(_wait(phone)))
    started = time.monotonic()

    waiting.start()
    time.sleep(SHORT_HOLD_SECONDS * 4)
    _send(signed_in, device)
    waiting.join(LONG_HOLD_SECONDS)

    assert answers and answers[0].get_json()["check_in"] is True
    assert time.monotonic() - started < LONG_HOLD_SECONDS


def test_once_delivered_the_wait_asks_for_no_check_in(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    _send(signed_in, device)
    mark = _wait(phone).get_json()["seen"]
    [message] = _fetch(phone)
    _seen(phone, delivered=[message["id"]])

    answer = _wait(phone, seen=mark).get_json()

    assert answer == {"check_in": False, "seen": 0}


def test_a_busy_phone_is_skipped_and_the_rest_get_it(enrolled, signed_in, api_client, monkeypatch):
    device, phone = enrolled
    other_device = make_device(mac="aa:bb:cc:dd:ee:02", label="Other phone")
    assert Phone(api_client).enrol(_token(other_device)).status_code == 201
    monkeypatch.setattr(phone_messages, "MAX_PER_WINDOW", 1)
    _send(signed_in, device)

    response = signed_in.post("/api/v1/managed/messages", json={"sender": "Dad", "text": "Bedtime"})

    assert response.status_code == 201
    notice = response.get_json()["notice"]
    assert notice["code"] == "managed.messages.sent_some"
    assert notice["params"]["phones"] == "Spare phone"
    [sending] = [m for m in signed_in.get("/api/v1/managed/messages").get_json()["messages"] if m["text"] == "Bedtime"]
    assert [p["label"] for p in sending["phones"]] == ["Other phone"]


def test_a_phone_that_missed_many_gets_the_rest_next_time(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(phone_messages, "MAX_PER_WINDOW", 100)
    monkeypatch.setattr(phone_messages, "MAX_LISTED", 3)
    for n in range(5):
        _send(signed_in, device, {"sender": "Mom", "text": f"m{n}"})
    _seen(phone, delivered=[_fetch(phone)[0]["id"]])

    first = _fetch(phone)
    assert [m["text"] for m in first] == ["m3", "m2", "m1"]
    _seen(phone, delivered=[m["id"] for m in first if not m["delivered"]])

    assert phone.heartbeat().get_json()["policy"]["messages"] is True
    second = _fetch(phone)
    assert [m["text"] for m in second if not m["delivered"]] == ["m0"]


def test_an_old_undelivered_message_is_not_waiting(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    _send(signed_in, device)
    _with_conn(lambda conn: conn.execute("UPDATE managed_messages SET sent_at = '2020-01-01T00:00:00Z'"))

    assert phone.heartbeat().get_json()["policy"]["messages"] is False
    assert _wait(phone).get_json() == {"check_in": False, "seen": 0}


def test_a_phone_with_notifications_off_says_so(enrolled, signed_in):
    device, phone = enrolled
    _send(signed_in, device)
    [message] = _fetch(phone)

    response = phone.send("POST", "/messages", {"delivered": [], "opened": [], "blocked": [message["id"]]})

    assert response.status_code == 204
    assert phone.heartbeat().get_json()["policy"]["messages"] is False
    assert _log(signed_in, device)[0]["phones"][0]["state"] == "blocked"

    _seen(phone, opened=[message["id"]])

    assert _log(signed_in, device)[0]["phones"][0]["state"] == "opened"


def test_receipts_for_more_messages_than_one_list_shows_are_taken(enrolled, signed_in):
    device, phone = enrolled
    _send(signed_in, device)
    [message] = _fetch(phone)

    assert _seen(phone, opened=[message["id"], *range(10_000, 10_200)]).status_code == 204

    assert _log(signed_in, device)[0]["phones"][0]["state"] == "opened"


def test_the_log_keeps_each_sending_whole(enrolled, signed_in, api_client, monkeypatch):
    device, _phone = enrolled
    other_device = make_device(mac="aa:bb:cc:dd:ee:02", label="Other phone")
    assert Phone(api_client).enrol(_token(other_device)).status_code == 201
    monkeypatch.setattr(phone_messages, "MAX_LISTED", 2)
    for n in range(3):
        signed_in.post("/api/v1/managed/messages", json={"sender": "Mom", "text": f"m{n}"})

    log = signed_in.get("/api/v1/managed/messages").get_json()["messages"]

    assert [m["text"] for m in log] == ["m2", "m1"]
    assert all(len(m["phones"]) == 2 for m in log)
    assert len({m["id"] for m in log}) == 2
