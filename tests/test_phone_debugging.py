"""USB debugging on a managed phone for one hour (internal #549,
services/phone_debugging.py): a parent opens it at home, the phone hears
an absolute end time, every change is in Events, and a phone still open
after the hour is a warning."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from webapi import remote_policy
from services.phone_debugging import EVENT_SOURCE, REPORT_GRACE, WINDOW
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

# Clock slack between the test and the box, in milliseconds.
SLACK_MS = 5_000


def _set(client, device, on=True):
    return client.put(f"/api/v1/devices/{device}/managed/debugging", json={"on": on})


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def _until(moment: datetime) -> None:
    value = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET debugging_until = ?", (value,)))


def test_debugging_is_locked_until_a_parent_opens_it(enrolled, signed_in):
    device, phone = enrolled

    policy = phone.heartbeat().get_json()["policy"]

    assert policy["debugging_until_ms"] is None
    managed = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]
    assert managed["debugging"] == {"until": None}


def test_opened_the_phone_hears_an_end_an_hour_away(enrolled, signed_in):
    device, phone = enrolled

    response = _set(signed_in, device)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.debugging.on"
    until_ms = phone.heartbeat().get_json()["policy"]["debugging_until_ms"]
    expected_ms = (time.time() + WINDOW.total_seconds()) * 1000
    assert abs(until_ms - expected_ms) < SLACK_MS
    assert signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["debugging"]["until"]
    assert _events()[0].startswith("A parent turned on USB debugging on Spare phone until ")


def test_closing_it_ends_the_window_now(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = _set(signed_in, device, on=False)

    assert response.get_json()["notice"]["code"] == "managed.debugging.off"
    assert phone.heartbeat().get_json()["policy"]["debugging_until_ms"] is None
    assert _events()[-1] == "A parent turned off USB debugging on Spare phone."


def test_closing_a_closed_window_changes_nothing(enrolled, signed_in):
    device, _phone = enrolled

    response = _set(signed_in, device, on=False)

    assert response.get_json()["notice"]["code"] == "managed.debugging.off"
    assert _events() == []


def test_a_window_past_its_end_is_locked(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)
    _until(datetime.now(timezone.utc) - timedelta(minutes=1))

    assert phone.heartbeat().get_json()["policy"]["debugging_until_ms"] is None


def test_it_is_at_home_only():
    assert remote_policy.AT_HOME_ONLY["put_device_managed_debugging"] == "debugging"


def test_the_phones_report_is_kept(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    phone.heartbeat(debugging=True)

    assert signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["heartbeat"]["debugging"] is True


def test_open_during_the_window_is_no_warning(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    phone.heartbeat(debugging=True)

    assert not any("says USB debugging is open" in e for e in _events())


def test_still_open_after_the_hour_is_a_warning_once(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)
    phone.heartbeat(debugging=True)
    ended = datetime.now(timezone.utc) - REPORT_GRACE - timedelta(minutes=1)
    _until(ended)
    # The check-in during the window came before its end.
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET heartbeat_at = ?",
                                         ((ended - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),)))

    phone.heartbeat(debugging=True)
    phone.heartbeat(debugging=True)

    warnings = [e for e in _events() if "says USB debugging is open" in e]
    assert warnings == ["Spare phone says USB debugging is open, but no window is."]


def test_open_without_any_window_is_a_warning(enrolled):
    _device, phone = enrolled

    phone.heartbeat(debugging=True)

    assert _events() == ["Spare phone says USB debugging is open, but no window is."]


def test_enrolling_again_closes_the_window(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)
    again = Phone(phone.client)

    assert again.enrol(_token(device)).status_code == 201

    assert _row("managed_devices", device)["debugging_until"] is None
