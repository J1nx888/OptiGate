"""Safety scanning on a managed phone, slice 2a (internal #534,
services/phone_safety.py, the internal design notes 4.1 and 13):
a parent turns it on at home, the phone hears through its held
connection, every change is in Events, and the phone's own account of
its access shows on the device page. Nothing is scanned yet."""
from __future__ import annotations

import threading
import time

import pytest

import backup
import db
import managed_api
from services.phone_safety import CHANGE_EXPIRY_MS, EVENT_SOURCE, REASONS
from test_locate_now import LONG_HOLD_SECONDS, SHORT_HOLD_SECONDS, _wait
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from webapi import remote_policy

ALERTS_TABLE = "managed_safety_alerts"


def _set(client, device, scanning=True):
    return client.put(f"/api/v1/devices/{device}/managed/safety", json={"scanning": scanning})


def _managed(client, device) -> dict:
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


@pytest.mark.parametrize("wanted, state", [("yes", "stopped"), ("no", "left_out"), ("", "left_out")])
def test_the_phones_page_and_health_say_how_the_boxs_checker_stands(enrolled, signed_in, monkeypatch, wanted, state):
    device, _phone = enrolled
    monkeypatch.setenv("SAFETY_CHECKER", wanted)
    _set(signed_in, device)

    assert _managed(signed_in, device)["safety"]["checker"] == state
    host = signed_in.get("/api/v1/health?page=host").get_json()["safety_checker"]
    assert host["state"] == state and len(host["phones"]) == 1


def test_scanning_is_off_until_a_parent_turns_it_on(enrolled, signed_in):
    device, phone = enrolled

    policy = phone.heartbeat().get_json()["policy"]

    assert policy["safety_scan"] is False
    assert _managed(signed_in, device)["safety"]["scanning"] is False


def test_turned_on_the_phone_hears_it_and_events_has_it(enrolled, signed_in):
    device, phone = enrolled

    response = _set(signed_in, device)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.safety.on"
    assert phone.heartbeat().get_json()["policy"]["safety_scan"] is True
    assert _managed(signed_in, device)["safety"]["scanning"] is True
    assert _events() == ["A parent turned on safety scanning for Spare phone."]


def test_turned_off_again(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = _set(signed_in, device, scanning=False)

    assert response.get_json()["notice"]["code"] == "managed.safety.off"
    assert phone.heartbeat().get_json()["policy"]["safety_scan"] is False
    assert _events()[-1] == "A parent turned off safety scanning for Spare phone."


def test_the_same_value_again_changes_nothing(enrolled, signed_in):
    device, _phone = enrolled

    response = _set(signed_in, device, scanning=False)

    assert response.get_json()["notice"]["code"] == "managed.safety.off"
    assert _events() == []
    assert _row("managed_devices", device)["safety_changed_ms"] is None


def test_the_switch_is_at_home_only(api_client):
    assert remote_policy.AT_HOME_ONLY["put_device_managed_safety"] == "safety"
    assert "safety" in remote_policy.AREA_TEXT


def test_a_phone_not_managed_is_refused(ready, signed_in):
    response = _set(signed_in, ready)

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "managed.not_managed"


def test_a_change_ends_a_wait_already_open(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", LONG_HOLD_SECONDS)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(_wait(phone)))
    started = time.monotonic()

    waiting.start()
    time.sleep(SHORT_HOLD_SECONDS * 4)
    _set(signed_in, device)
    waiting.join(LONG_HOLD_SECONDS)

    assert answers and answers[0].get_json()["check_in"] is True
    assert time.monotonic() - started < LONG_HOLD_SECONDS


def test_once_the_phone_checked_in_the_wait_asks_for_nothing(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    _set(signed_in, device)
    mark = _wait(phone).get_json()["seen"]
    assert mark > 0

    phone.heartbeat()

    assert _wait(phone, seen=mark).get_json() == {"check_in": False, "seen": 0}
    assert _row("managed_devices", device)["safety_changed_ms"] is None


def test_a_change_after_the_policy_was_read_stays_waiting(enrolled, signed_in, monkeypatch):
    """The heartbeat clears only the change it sent: a newer one, made
    while the heartbeat ran, still wakes the phone."""
    device, phone = enrolled
    _set(signed_in, device)
    newer_ms = int(time.time() * 1000) + 1
    real_policy = managed_api.ManagedApi._policy_of

    def policy_then_change(self, managed_phone):
        answer = real_policy(self, managed_phone)
        _with_conn(lambda conn: conn.execute(
            "UPDATE managed_devices SET safety_scan = 0, safety_changed_ms = ?", (newer_ms,)))
        return answer

    monkeypatch.setattr(managed_api.ManagedApi, "_policy_of", policy_then_change)
    phone.heartbeat()

    assert _row("managed_devices", device)["safety_changed_ms"] == newer_ms


def test_an_old_change_no_longer_wakes_the_phone(enrolled, signed_in, monkeypatch):
    device, phone = enrolled
    monkeypatch.setattr(managed_api, "HOLD_SECONDS", SHORT_HOLD_SECONDS)
    _set(signed_in, device)
    old_ms = int(time.time() * 1000) - CHANGE_EXPIRY_MS - 1
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET safety_changed_ms = ?", (old_ms,)))

    assert _wait(phone).get_json() == {"check_in": False, "seen": 0}


def test_the_phone_says_how_scanning_stands(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = phone.heartbeat(safety_state="degraded", safety_reasons=["no_all_files"])

    assert response.status_code == 200, response.get_json()
    heartbeat = _managed(signed_in, device)["heartbeat"]
    assert heartbeat["safety_state"] == "degraded"
    assert heartbeat["safety_reasons"] == ["no_all_files"]


def test_an_app_before_it_says_nothing(enrolled, signed_in):
    device, phone = enrolled

    phone.heartbeat()

    heartbeat = _managed(signed_in, device)["heartbeat"]
    assert heartbeat["safety_state"] is None
    assert heartbeat["safety_reasons"] is None
    assert (heartbeat["safety_waiting"], heartbeat["safety_oldest_found_ms"], heartbeat["safety_vanished"]) == (
        None, None, None)


def test_the_phone_says_what_it_found_and_what_went_unchecked(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = phone.heartbeat(safety_state="waiting", safety_reasons=[], safety_waiting=3,
                               safety_oldest_found_ms=1_795_700_000_000, safety_vanished=1)

    assert response.status_code == 200, response.get_json()
    heartbeat = _managed(signed_in, device)["heartbeat"]
    assert (heartbeat["safety_waiting"], heartbeat["safety_oldest_found_ms"], heartbeat["safety_vanished"]) == (
        3, 1_795_700_000_000, 1)


def test_the_phone_says_how_many_photos_it_checked(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = phone.heartbeat(safety_state="scanning", safety_reasons=[], safety_waiting=0,
                               safety_oldest_found_ms=None, safety_vanished=0, safety_checked=5)

    assert response.status_code == 200, response.get_json()
    assert _managed(signed_in, device)["heartbeat"]["safety_checked"] == 5


def test_the_phone_says_how_far_the_setup_scan_is(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = phone.heartbeat(safety_state="scanning", safety_reasons=[], safety_setup_total=3000,
                               safety_setup_left=1200, safety_setup_waiting="charging")

    assert response.status_code == 200, response.get_json()
    heartbeat = _managed(signed_in, device)["heartbeat"]
    assert (heartbeat["safety_setup_total"], heartbeat["safety_setup_left"], heartbeat["safety_setup_waiting"]) == (
        3000, 1200, "charging")


def test_an_app_before_the_setup_scan_says_nothing_of_it(enrolled, signed_in):
    device, phone = enrolled

    phone.heartbeat(safety_state="scanning", safety_reasons=[])

    assert _managed(signed_in, device)["heartbeat"]["safety_setup_total"] is None


def test_an_app_before_the_checks_says_nothing_of_them(enrolled, signed_in):
    device, phone = enrolled

    phone.heartbeat(safety_state="waiting", safety_reasons=[], safety_waiting=0, safety_vanished=0)

    assert _managed(signed_in, device)["heartbeat"]["safety_checked"] is None


def test_before_the_first_unlock_nothing_found_is_said(enrolled, signed_in):
    device, phone = enrolled

    response = phone.heartbeat(safety_state="waiting", safety_reasons=[], safety_oldest_found_ms=None)

    assert response.status_code == 200, response.get_json()
    assert _managed(signed_in, device)["heartbeat"]["safety_waiting"] is None


@pytest.mark.parametrize("changes", [
    pytest.param({"safety_state": "found"}, id="unknown-state"),
    pytest.param({"safety_state": True}, id="state-not-text"),
    pytest.param({"safety_reasons": ["no_camera"]}, id="unknown-reason"),
    pytest.param({"safety_reasons": "no_all_files"}, id="reasons-not-a-list"),
    pytest.param({"safety_reasons": [*REASONS, "no_all_files"]}, id="too-many-reasons"),
    pytest.param({"safety_waiting": -1}, id="negative-waiting"),
    pytest.param({"safety_waiting": "3"}, id="waiting-not-a-number"),
    pytest.param({"safety_vanished": True}, id="vanished-not-a-number"),
    pytest.param({"safety_checked": -1}, id="negative-checked"),
    pytest.param({"safety_checked": "5"}, id="checked-not-a-number"),
    pytest.param({"safety_oldest_found_ms": -5}, id="negative-oldest"),
    pytest.param({"safety_setup_total": 10}, id="setup-total-alone"),
    pytest.param({"safety_setup_left": 10}, id="setup-left-alone"),
    pytest.param({"safety_setup_total": 10, "safety_setup_left": 11}, id="setup-more-left-than-all"),
    pytest.param({"safety_setup_total": 10, "safety_setup_left": -1}, id="setup-negative-left"),
    pytest.param({"safety_setup_total": 10, "safety_setup_left": 5, "safety_setup_waiting": "wifi"},
                 id="setup-unknown-wait"),
])
def test_a_report_out_of_range_is_refused(enrolled, changes):
    _device, phone = enrolled

    assert phone.heartbeat(**changes).status_code == 400


SIGLIP_BYTES = 95_827_232


def test_the_phone_says_how_each_model_stands(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = phone.heartbeat(safety_state="degraded", safety_reasons=["model_failed"], safety_models=[
        {"model": "marqo", "state": "ready"},
        {"model": "nudenet", "state": "failed", "reason": "self_check"},
        {"model": "siglip", "state": "downloading", "received": 1_000_000, "size": SIGLIP_BYTES},
    ])

    assert response.status_code == 200, response.get_json()
    heartbeat = _managed(signed_in, device)["heartbeat"]
    assert heartbeat["safety_reasons"] == ["model_failed"]
    assert heartbeat["safety_models"] == [
        {"model": "marqo", "state": "ready", "reason": None, "received": None, "size": None},
        {"model": "nudenet", "state": "failed", "reason": "self_check", "received": None, "size": None},
        {"model": "siglip", "state": "downloading", "reason": None, "received": 1_000_000, "size": SIGLIP_BYTES},
    ]


def test_an_app_before_the_models_says_nothing_of_them(enrolled, signed_in):
    device, phone = enrolled

    phone.heartbeat(safety_state="waiting", safety_reasons=[])

    assert _managed(signed_in, device)["heartbeat"]["safety_models"] is None


@pytest.mark.parametrize("model", [
    pytest.param({"model": "marqo", "state": "loaded"}, id="unknown-state"),
    pytest.param({"model": "marqo", "state": "failed"}, id="failed-without-reason"),
    pytest.param({"model": "marqo", "state": "failed", "reason": "tired"}, id="unknown-reason"),
    pytest.param({"model": "marqo", "state": "ready", "reason": "mismatch"}, id="ready-with-reason"),
    pytest.param({"model": "siglip", "state": "downloading"}, id="download-without-progress"),
    pytest.param({"model": "siglip", "state": "downloading", "received": 5}, id="download-without-size"),
    pytest.param({"model": "siglip", "state": "ready", "received": 5, "size": 9}, id="progress-when-ready"),
    pytest.param({"model": "Marqo NSFW", "state": "ready"}, id="not-a-name"),
    pytest.param({"state": "ready"}, id="no-name"),
])
def test_a_model_report_out_of_range_is_refused(enrolled, model):
    _device, phone = enrolled

    assert phone.heartbeat(safety_models=[model]).status_code == 400


def test_too_many_models_are_refused(enrolled):
    _device, phone = enrolled

    models = [{"model": f"m{n}", "state": "ready"} for n in range(17)]

    assert phone.heartbeat(safety_models=models).status_code == 400


LAST_READ_MS = 1_764_880_000_000


def test_the_phone_says_what_each_reader_read(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device)

    response = phone.heartbeat(safety_state="scanning", safety_reasons=[], safety_reads=[
        {"reader": "sms", "count": 12, "last_ms": LAST_READ_MS},
        {"reader": "screen", "count": 0, "last_ms": None},
        {"reader": "google_app", "count": 3, "last_ms": LAST_READ_MS},
        {"reader": "conversation", "count": 1, "last_ms": LAST_READ_MS},
    ])

    assert response.status_code == 200, response.get_json()
    assert _managed(signed_in, device)["heartbeat"]["safety_reads"] == [
        {"reader": "sms", "count": 12, "last_ms": LAST_READ_MS},
        {"reader": "screen", "count": 0, "last_ms": None},
        {"reader": "google_app", "count": 3, "last_ms": LAST_READ_MS},
        {"reader": "conversation", "count": 1, "last_ms": LAST_READ_MS},
    ]


def test_an_app_before_the_reads_says_nothing_of_them(enrolled, signed_in):
    device, phone = enrolled

    phone.heartbeat(safety_state="waiting", safety_reasons=[])

    assert _managed(signed_in, device)["heartbeat"]["safety_reads"] is None


def test_a_reader_from_a_newer_app_is_dropped(enrolled, signed_in):
    device, phone = enrolled

    response = phone.heartbeat(safety_reads=[
        {"reader": "samsung_internet", "count": 4, "last_ms": LAST_READ_MS},
        {"reader": "sms", "count": 1, "last_ms": LAST_READ_MS},
    ])

    assert response.status_code == 200, response.get_json()
    assert _managed(signed_in, device)["heartbeat"]["safety_reads"] == [
        {"reader": "sms", "count": 1, "last_ms": LAST_READ_MS},
    ]


@pytest.mark.parametrize("reads", [
    pytest.param([{"reader": "sms", "count": 1}], id="count-without-time"),
    pytest.param([{"reader": "sms", "count": 0, "last_ms": 5}], id="time-without-count"),
    pytest.param([{"reader": "sms", "count": -1, "last_ms": 5}], id="negative-count"),
    pytest.param([{"reader": "sms", "count": 1, "last_ms": -5}], id="negative-time"),
    pytest.param([{"count": 1, "last_ms": 5}], id="no-reader"),
    pytest.param([{"reader": "sms", "count": 1, "last_ms": 5}] * 2, id="reader-twice"),
    pytest.param([{"reader": "x" * 33, "count": 1, "last_ms": 5}], id="reader-too-long"),
    pytest.param([{"reader": f"r{n}", "count": 1, "last_ms": 5} for n in range(17)], id="too-many"),
])
def test_a_read_report_out_of_range_is_refused(enrolled, reads):
    _device, phone = enrolled

    assert phone.heartbeat(safety_reads=reads).status_code == 400


def test_enrolled_again_the_phone_starts_with_scanning_off(enrolled, signed_in, api_client):
    device, _phone = enrolled
    _set(signed_in, device)

    again = Phone(api_client)
    assert again.enrol(_token(device)).status_code == 201

    assert again.heartbeat().get_json()["policy"]["safety_scan"] is False
    row = _row("managed_devices", device)
    assert (row["safety_scan"], row["safety_changed_ms"]) == (0, None)


def test_the_alerts_table_exists_empty_and_never_in_a_backup(enrolled):
    assert _with_conn(lambda conn: conn.execute(f"SELECT COUNT(*) FROM {ALERTS_TABLE}").fetchone()[0]) == 0
    assert ALERTS_TABLE in backup.EXCLUDED_TABLES


def test_an_alert_goes_with_the_phones_management(enrolled):
    device, _phone = enrolled

    def add_and_drop(conn):
        managed_id = conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device,)).fetchone()[0]
        conn.execute(
            f"INSERT INTO {ALERTS_TABLE} (managed_device_id, kind, record, found_at, received_at) "
            "VALUES (?, 'deleted_unscanned', '{}', ?, ?)",
            (managed_id, db.now_iso(), db.now_iso()),
        )
        conn.execute("DELETE FROM managed_devices WHERE id = ?", (managed_id,))
        return conn.execute(f"SELECT COUNT(*) FROM {ALERTS_TABLE}").fetchone()[0]

    assert _with_conn(add_and_drop) == 0

