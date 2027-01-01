"""The emergency bypass on a managed phone (services/phone_bypass.py): the
phone reports its newest bypasses in every heartbeat, each start and end
is one Events entry and one ntfy alert, and a parent can end one from the
device page."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest

from ntfy_sender import NtfySender
from services.phone_bypass import EVENT_SOURCE, KEEP, BypassRecord
from services.phone_clock import PhoneClock
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

HOUR_MS = 60 * 60 * 1000
# This morning: one that ended long ago is only history.
START_MS = int(time.time() * 1000) - 6 * HOUR_MS


class _Sender:
    """Records alerts instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def configured(self) -> bool:
        return True

    def send(self, message: str, click: str = "") -> None:
        self.sent.append(message)


@pytest.fixture
def pushes(monkeypatch):
    recorder = _Sender()
    monkeypatch.setattr(NtfySender, "from_settings", classmethod(lambda cls, conn, **kwargs: recorder))
    return recorder


def _record(until_ms=None, end_ms=None, ending=None, code="parent_code", start_ms=START_MS) -> dict:
    return {"start_ms": start_ms, "until_ms": until_ms, "code": code, "end_ms": end_ms, "ending": ending}


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def _bypass(client, device) -> dict:
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["bypass"]


def test_no_bypass_reported_means_none(enrolled, signed_in, pushes):
    device, phone = enrolled

    policy = phone.heartbeat().get_json()["policy"]

    assert policy["bypass_end"] is False
    assert _bypass(signed_in, device) == {"active": None, "recent": []}
    assert pushes.sent == []


def test_a_start_is_logged_and_pushed_once(enrolled, signed_in, pushes):
    device, phone = enrolled

    for _ in range(3):
        response = phone.heartbeat(lockdown=False, bypasses=[_record(until_ms=START_MS + HOUR_MS)])
        assert response.status_code == 200, response.get_json()

    events = _events()
    assert len(events) == 1
    assert events[0].startswith("A parent turned off OptiGate's filtering on Spare phone at ")
    assert "with the parent code, until " in events[0]
    assert pushes.sent == [f"OptiGate: {events[0]}"]
    active = _bypass(signed_in, device)["active"]
    assert active["code"] == "parent_code"
    assert active["until"] is not None
    assert active["restore_requested"] is False


def test_the_heartbeat_keeps_when_the_bypass_started(enrolled, pushes):
    _device, phone = enrolled

    phone.heartbeat(lockdown=False, bypasses=[_record()])

    heartbeat = _with_conn(lambda conn: conn.execute("SELECT heartbeat FROM managed_devices").fetchone()[0])
    assert f'"bypass_since_ms": {START_MS}' in heartbeat


def test_the_heartbeat_keeps_the_phones_wifi_address(enrolled, pushes):
    _device, phone = enrolled

    assert phone.heartbeat(wifi_address="192.168.1.200").status_code == 200

    heartbeat = _with_conn(lambda conn: conn.execute("SELECT heartbeat FROM managed_devices").fetchone()[0])
    assert '"wifi_address": "192.168.1.200"' in heartbeat


@pytest.mark.parametrize("address", ["", "192.168.1", "fe80::1", "home", 5], ids=["empty", "short", "ipv6", "name", "number"])
def test_a_wifi_address_that_is_not_ipv4_is_refused(enrolled, pushes, address):
    _device, phone = enrolled

    assert phone.heartbeat(wifi_address=address).status_code == 400


def test_an_end_is_logged_and_pushed_once(enrolled, signed_in, pushes):
    device, phone = enrolled
    phone.heartbeat(lockdown=False, bypasses=[_record()])

    ended = _record(end_ms=START_MS + HOUR_MS, ending="box_back")
    phone.heartbeat(bypasses=[ended])
    phone.heartbeat(bypasses=[ended])

    events = _events()
    assert len(events) == 2
    assert events[1].startswith("OptiGate's filtering is back on on Spare phone since ")
    assert events[1].endswith(": OptiGate was back.")
    assert len(pushes.sent) == 2
    bypass = _bypass(signed_in, device)
    assert bypass["active"] is None
    assert bypass["recent"][0]["ending"] == "box_back"


def test_a_bypass_first_heard_after_it_ended_is_one_entry(enrolled, pushes):
    _device, phone = enrolled

    phone.heartbeat(bypasses=[_record(until_ms=START_MS + HOUR_MS, end_ms=START_MS + HOUR_MS, ending="time_up",
                                      code="recovery_code")])

    events = _events()
    assert len(events) == 1
    assert "with the recovery code. It ended because the time ran out." in events[0]


def test_a_parent_ends_it_from_the_dashboard(enrolled, signed_in, pushes):
    device, phone = enrolled
    phone.heartbeat(lockdown=False, bypasses=[_record(until_ms=START_MS + 4 * HOUR_MS)])

    response = signed_in.post(f"/api/v1/devices/{device}/managed/bypass/restore")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.bypass.restore_requested"
    assert _bypass(signed_in, device)["active"]["restore_requested"] is True
    assert _events()[-1] == "A parent asked to turn OptiGate's filtering back on on Spare phone."
    policy = phone.heartbeat(lockdown=False, bypasses=[_record(until_ms=START_MS + 4 * HOUR_MS)]).get_json()["policy"]
    assert policy["bypass_end"] is True

    ended = _record(until_ms=START_MS + 4 * HOUR_MS, end_ms=START_MS + HOUR_MS, ending="dashboard")
    policy = phone.heartbeat(bypasses=[ended]).get_json()["policy"]
    assert policy["bypass_end"] is False


def test_ending_none_is_refused(enrolled, signed_in, pushes):
    device, _phone = enrolled

    response = signed_in.post(f"/api/v1/devices/{device}/managed/bypass/restore")

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.bypass.none"


def test_a_new_bypass_does_not_inherit_an_old_restore(enrolled, signed_in, pushes):
    device, phone = enrolled
    phone.heartbeat(lockdown=False, bypasses=[_record()])
    signed_in.post(f"/api/v1/devices/{device}/managed/bypass/restore")
    phone.heartbeat(bypasses=[_record(end_ms=START_MS + 1, ending="dashboard")])

    later = _record(start_ms=START_MS + HOUR_MS)
    policy = phone.heartbeat(lockdown=False, bypasses=[later, _record(end_ms=START_MS + 1, ending="dashboard")])

    assert policy.get_json()["policy"]["bypass_end"] is False


@pytest.mark.parametrize("record", [
    pytest.param(_record(until_ms=START_MS), id="until-before-start"),
    pytest.param(_record(end_ms=START_MS + 1), id="end-without-ending"),
    pytest.param(_record(ending="box_back"), id="ending-without-end"),
    pytest.param(_record(code="guess"), id="unknown-code"),
    pytest.param(_record(end_ms=START_MS + 1, ending="never"), id="unknown-ending"),
])
def test_a_bad_record_is_left_out_and_the_check_in_counts(enrolled, pushes, record):
    device, phone = enrolled

    response = phone.heartbeat(bypasses=[record])

    assert response.status_code == 200
    assert _row("managed_devices", device)["heartbeat_at"] is not None
    assert _events() == []


def test_of_more_than_the_whole_log_the_newest_count(enrolled, pushes):
    _device, phone = enrolled
    records = [_record(start_ms=START_MS + i, end_ms=START_MS + i, ending="phone") for i in range(21)]

    assert phone.heartbeat(bypasses=records).status_code == 200
    assert len(_events()) == 20


def test_a_newer_start_closes_an_older_one_still_open(enrolled, signed_in, pushes):
    device, phone = enrolled
    phone.heartbeat(lockdown=False, bypasses=[_record()])

    phone.heartbeat(lockdown=False, bypasses=[_record(start_ms=START_MS + HOUR_MS)])

    bypass = _bypass(signed_in, device)
    assert bypass["active"]["since"] == PhoneClock.iso(START_MS + HOUR_MS)
    assert bypass["recent"][0]["ending"] == "superseded"


def test_without_pushes_it_is_only_in_events(enrolled, pushes):
    _device, phone = enrolled
    pushes.configured = lambda: False

    phone.heartbeat(lockdown=False, bypasses=[_record()])

    assert len(_events()) == 1
    assert pushes.sent == []
    errors = _with_conn(lambda conn: conn.execute(
        "SELECT COUNT(*) FROM system_events WHERE severity = 'error' AND message LIKE '%ntfy%'").fetchone()[0])
    assert errors == 0


def test_old_rows_are_pruned(enrolled, pushes):
    _device, phone = enrolled
    phone.heartbeat(bypasses=[_record(end_ms=START_MS + 1, ending="phone")])
    _with_conn(lambda conn: conn.execute("UPDATE managed_bypasses SET heard_at = '2000-01-01T00:00:00Z'"))
    assert KEEP.days >= 365

    phone.heartbeat()

    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_bypasses").fetchone()[0]) == 0


def test_a_record_checks_itself():
    with pytest.raises(ValueError):
        BypassRecord(started_ms=0, until_ms=None, code="parent_code", ended_ms=None, ending=None)
    assert BypassRecord(START_MS, None, "parent_code", None, None).active()


def test_a_phone_enrolled_again_has_no_bypass_on(enrolled, signed_in, pushes, api_client):
    device, phone = enrolled
    phone.heartbeat(lockdown=False, bypasses=[_record()])

    assert Phone(api_client).enrol(_token(device)).status_code == 201

    bypass = _bypass(signed_in, device)
    assert bypass["active"] is None
    assert [item["ending"] for item in bypass["recent"]] == ["removed"]


def _ended_ago(age: timedelta) -> dict:
    end_ms = int((time.time() - age.total_seconds()) * 1000)
    return _record(start_ms=end_ms - HOUR_MS, end_ms=end_ms, ending="phone")


def test_a_bypass_heard_of_days_after_it_ended_is_logged_but_not_pushed(enrolled, signed_in, pushes):
    device, phone = enrolled

    phone.heartbeat(bypasses=[_ended_ago(timedelta(days=3))])

    assert len(_events()) == 1
    assert pushes.sent == []
    assert len(_bypass(signed_in, device)["recent"]) == 1


def test_a_bypass_older_than_the_log_is_never_told_again(enrolled, signed_in, pushes):
    device, phone = enrolled

    for _ in range(2):
        phone.heartbeat(bypasses=[_ended_ago(KEEP + timedelta(days=1))])

    assert (_events(), pushes.sent) == ([], [])
    assert _bypass(signed_in, device)["recent"] == []
