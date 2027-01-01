"""Check in now (services/phone_check_in.py): the ask reaches a waiting
phone at once, and the box tells a phone that reported from one that only
heard the ask and one that can't be reached."""
from __future__ import annotations

import threading
import time

import managed_api
import pytest
from services.phone_check_in import ANSWERED, NOT_REPORTING, UNREACHABLE, WAITING, CheckInAsk, CheckInAsks
from test_locate_now import LONG_HOLD_SECONDS, SHORT_HOLD_SECONDS, _wait
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _token, ca_file, enrolled, fresh_enrol_limiter, ready,
)

PHONE = 7
START_SECONDS = 1_800_000_000
START_MS = START_SECONDS * 1000
PATIENCE_SECONDS = CheckInAsk.PATIENCE_MS / 1000
KEEP_SECONDS = CheckInAsk.KEEP_MS / 1000


class Clock:
    def __init__(self) -> None:
        self.now = float(START_SECONDS)

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def asks(clock):
    return CheckInAsks(clock)


def _ask(client, device):
    return client.post(f"/api/v1/devices/{device}/managed/check-in", json={})


def _state(client, device):
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["check_in"]


def test_without_an_ask_there_is_nothing_to_say(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat()

    assert _state(signed_in, device) is None


def test_the_phones_next_report_answers_it(enrolled, signed_in):
    device, phone = enrolled

    response = _ask(signed_in, device)

    assert response.get_json()["notice"]["code"] == "managed.check_in.asked"
    assert _state(signed_in, device) == WAITING

    phone.heartbeat()

    assert _state(signed_in, device) == ANSWERED


def test_a_held_connection_already_open_hears_it_at_once(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", LONG_HOLD_SECONDS)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(_wait(phone)))
    started = time.monotonic()

    waiting.start()
    time.sleep(SHORT_HOLD_SECONDS * 4)
    _ask(signed_in, device)
    waiting.join(LONG_HOLD_SECONDS)

    assert answers and answers[0].get_json()["check_in"] is True
    assert time.monotonic() - started < LONG_HOLD_SECONDS


def test_hearing_it_does_not_ask_the_phone_again(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    _ask(signed_in, device)
    seen = _wait(phone).get_json()["seen"]

    assert _wait(phone, seen).get_json() == {"check_in": False, "seen": seen}

    phone.heartbeat()

    assert _wait(phone, seen).get_json() == {"check_in": False, "seen": 0}


def test_a_phone_set_up_again_starts_without_one(enrolled, signed_in, api_client):
    device, _phone = enrolled
    _ask(signed_in, device)

    assert Phone(api_client).enrol(_token(device)).status_code == 201

    assert _state(signed_in, device) is None


def test_a_device_without_the_app_is_refused(signed_in, ready):
    response = _ask(signed_in, ready)

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "managed.not_managed"


def test_a_phone_that_never_hears_it_is_unreachable(asks, clock):
    asks.ask(PHONE)

    clock.now += PATIENCE_SECONDS
    assert asks.state(PHONE) == WAITING

    clock.now += 1
    assert asks.state(PHONE) == UNREACHABLE
    assert asks.wanted(PHONE) == 0


def test_a_phone_that_hears_it_but_sends_no_report_is_told_apart(asks, clock):
    asks.ask(PHONE)
    asks.heard(PHONE, asks.wanted(PHONE))

    clock.now += PATIENCE_SECONDS + 1

    assert asks.state(PHONE) == NOT_REPORTING


def test_a_phone_that_names_an_older_ask_has_not_heard_this_one(asks, clock):
    asks.ask(PHONE)
    asks.heard(PHONE, START_MS - 1)

    clock.now += PATIENCE_SECONDS + 1

    assert asks.state(PHONE) == UNREACHABLE


def test_a_late_report_still_answers_it(asks, clock):
    asks.ask(PHONE)
    clock.now += PATIENCE_SECONDS + 1

    asks.answered(PHONE)

    assert asks.state(PHONE) == ANSWERED


def test_pressing_again_keeps_the_waiting_one_and_replaces_a_finished_one(asks, clock):
    asks.ask(PHONE)
    clock.now += 1
    asks.ask(PHONE)
    assert asks.wanted(PHONE) == START_MS

    asks.answered(PHONE)
    asks.ask(PHONE)

    assert asks.state(PHONE) == WAITING
    assert asks.wanted(PHONE) == START_MS + 1000


def test_the_result_is_dropped_after_a_while(asks, clock):
    asks.ask(PHONE)
    asks.answered(PHONE)

    clock.now += KEEP_SECONDS + 1

    assert asks.state(PHONE) is None
