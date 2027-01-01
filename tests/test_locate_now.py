"""Locate now and the phones' held connection (internal #532,
services/phone_wake.py): a parent's request reaches a waiting phone at
once, the next check-in carries it otherwise, and the phone's answer
clears it."""
from __future__ import annotations

import threading
import time

import managed_api
from services import phone_location
from services.phone_wake import PhoneWake
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from test_phone_location import _fix, _share

# Long enough that a test only passes when the wait ended early.
LONG_HOLD_SECONDS = 10
SHORT_HOLD_SECONDS = 0.05


def _locate(client, device):
    return client.post(f"/api/v1/devices/{device}/managed/location/locate", json={})


def _wait(phone, seen=0, sent_ms=None):
    return phone.send("POST", "/wait", {"seen": seen}, sent_ms=sent_ms)


def _locating(client, device) -> bool:
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["location"]["locating"]


def test_locate_now_needs_sharing(enrolled, signed_in):
    device, _phone = enrolled

    response = _locate(signed_in, device)

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.location.not_sharing"


def test_the_next_check_in_carries_it_and_the_answer_clears_it(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)

    response = _locate(signed_in, device)

    assert response.get_json()["notice"]["code"] == "managed.location.locating"
    assert _locating(signed_in, device)
    request_ms = phone.heartbeat().get_json()["policy"]["locate"]
    assert request_ms > 0

    phone.heartbeat(**_fix(), location_located=request_ms)

    assert not _locating(signed_in, device)
    assert phone.heartbeat().get_json()["policy"]["locate"] is None


def test_an_answer_to_an_older_request_leaves_the_new_one(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    _locate(signed_in, device)
    request_ms = phone.heartbeat().get_json()["policy"]["locate"]

    phone.heartbeat(location_located=request_ms - 1)

    assert phone.heartbeat().get_json()["policy"]["locate"] == request_ms


def test_tapping_again_keeps_the_waiting_request(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    _locate(signed_in, device)
    first = phone.heartbeat().get_json()["policy"]["locate"]

    _locate(signed_in, device)

    assert phone.heartbeat().get_json()["policy"]["locate"] == first


def test_an_unanswered_request_expires(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    _locate(signed_in, device)
    old_ms = int(time.time() * 1000) - phone_location.LOCATE_EXPIRY_MS - 1
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET locate_requested_ms = ?", (old_ms,)))

    assert phone.heartbeat().get_json()["policy"]["locate"] is None
    assert not _locating(signed_in, device)


def test_turning_sharing_off_drops_the_request(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    _locate(signed_in, device)

    _share(signed_in, device, sharing=False)

    assert _row("managed_devices", device)["locate_requested_ms"] is None


def test_a_waiting_phone_hears_at_once_of_a_request_it_has_not_seen(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", LONG_HOLD_SECONDS)
    _share(signed_in, device)
    _locate(signed_in, device)
    started = time.monotonic()

    answer = _wait(phone).get_json()

    assert answer["check_in"] is True
    assert answer["seen"] > 0
    assert time.monotonic() - started < LONG_HOLD_SECONDS


def test_with_nothing_new_the_wait_ends_without_a_check_in(enrolled, monkeypatch):
    _device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)

    response = _wait(phone)

    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"check_in": False, "seen": 0}


def test_a_request_ends_a_wait_already_open(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", LONG_HOLD_SECONDS)
    _share(signed_in, device)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(_wait(phone)))
    started = time.monotonic()

    waiting.start()
    time.sleep(SHORT_HOLD_SECONDS * 4)
    _locate(signed_in, device)
    waiting.join(LONG_HOLD_SECONDS)

    assert answers and answers[0].get_json()["check_in"] is True
    assert time.monotonic() - started < LONG_HOLD_SECONDS


def test_the_wait_keeps_its_own_order_beside_the_other_requests(enrolled, monkeypatch):
    _device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    earlier_ms = phone.sent_ms + 1

    assert phone.heartbeat().status_code == 200
    assert _wait(phone, sent_ms=earlier_ms).status_code == 200
    assert phone.heartbeat().status_code == 200


def test_a_replayed_wait_is_refused(enrolled, monkeypatch):
    _device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    sent_ms = phone.sent_ms + 1
    _wait(phone, sent_ms=sent_ms)

    response = _wait(phone, sent_ms=sent_ms)

    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "managed.replayed"


def test_too_many_waiting_answer_at_once():
    wake = PhoneWake()
    wake._waiting = PhoneWake.MAX_WAITING
    started = time.monotonic()

    wake.wait(1, wake.start(1), LONG_HOLD_SECONDS)

    assert time.monotonic() - started < LONG_HOLD_SECONDS


def test_a_phones_new_request_ends_its_older_one():
    wake = PhoneWake()
    mark = wake.start(1)
    ended = threading.Event()
    older = threading.Thread(target=lambda: (wake.wait(1, mark, LONG_HOLD_SECONDS), ended.set()))

    older.start()
    time.sleep(SHORT_HOLD_SECONDS)
    wake.start(1)
    older.join(LONG_HOLD_SECONDS)

    assert ended.is_set()


def test_a_call_made_before_the_wait_began_is_seen():
    wake = PhoneWake()
    mark = wake.start(1)
    wake.call(1)
    started = time.monotonic()

    wake.wait(1, mark, LONG_HOLD_SECONDS)

    assert time.monotonic() - started < LONG_HOLD_SECONDS
